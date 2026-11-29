"""Portal answer feedback & repair outcome service (`answer_feedback` table).

Stored for human review only; never read by KnowledgeStore or retrieval.
"""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any, Dict, List, Optional

from project.portal.auth import Principal
from project.portal.db import audit
from project.portal.rbac import require

VALID_OUTCOMES = ("worked", "partly_worked", "failed")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the `answer_feedback` table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS answer_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trace_id TEXT NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id),
            helpful INTEGER CHECK (helpful IS NULL OR helpful IN (0, 1)),
            repair_outcome TEXT CHECK (repair_outcome IS NULL OR repair_outcome IN ('worked', 'partly_worked', 'failed')),
            note TEXT,
            created_at TEXT NOT NULL
        )
        """
    )


def submit_feedback(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    trace_id: str,
    helpful: Optional[bool] = None,
    repair_outcome: Optional[str] = None,
    note: Optional[str] = None,
) -> int:
    """Record helpfulness and/or repair outcome for `trace_id`, enforcing `feedback:submit`."""
    require(principal, "feedback:submit")
    assert principal is not None
    trace_row = conn.execute(
        "SELECT 1 FROM chat_log WHERE trace_id = ? AND user_id = ? LIMIT 1",
        (trace_id, principal.user_id),
    ).fetchone()
    if trace_row is None:
        raise ValueError(f"Unknown trace_id '{trace_id}' for user '{principal.username}'.")
    if helpful is None and repair_outcome is None and not (note and note.strip()):
        raise ValueError("Provide helpful, repair_outcome, or note.")
    if repair_outcome is not None and repair_outcome not in VALID_OUTCOMES:
        raise ValueError(f"Invalid repair_outcome '{repair_outcome}'. Expected one of {VALID_OUTCOMES}.")

    helpful_int: Optional[int] = None if helpful is None else (1 if helpful else 0)
    clean_note = note.strip() if note else None
    cur = conn.execute(
        """
        INSERT INTO answer_feedback (trace_id, user_id, helpful, repair_outcome, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (trace_id, principal.user_id, helpful_int, repair_outcome, clean_note, _utc_now_iso()),
    )
    conn.commit()
    row_id = int(cur.lastrowid)
    audit(
        conn,
        principal,
        "submit_feedback",
        f"trace:{trace_id}",
        {"helpful": helpful, "repair_outcome": repair_outcome},
    )
    return row_id


def list_for_trace(conn: sqlite3.Connection, trace_id: str) -> List[Dict[str, Any]]:
    """List feedback rows for a trace (read-only helper)."""
    rows = conn.execute(
        """
        SELECT id, trace_id, user_id, helpful, repair_outcome, note, created_at
        FROM answer_feedback
        WHERE trace_id = ?
        ORDER BY id DESC
        """,
        (trace_id,),
    ).fetchall()
    return [dict(r) for r in rows]
