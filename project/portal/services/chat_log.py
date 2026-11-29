"""Portal chat log service (`chat_log` table in `portal.sqlite3`)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any, Dict, List, Optional

from project.portal.auth import Principal
from project.portal.db import audit
from project.portal.rbac import require


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the `chat_log` table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trace_id TEXT NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id),
            query TEXT NOT NULL,
            machine_id TEXT,
            asset_id TEXT,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )


def log_chat(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    trace_id: str,
    query: str,
    machine_id: Optional[str] = None,
    asset_id: Optional[str] = None,
    result: Any = None,
) -> int:
    """Persist a worker chat run and answer snapshot, enforcing `chat:ask`."""
    require(principal, "chat:ask")
    assert principal is not None
    result_json = result if isinstance(result, str) else json.dumps(result or {}, sort_keys=True)
    cur = conn.execute(
        """
        INSERT INTO chat_log (trace_id, user_id, query, machine_id, asset_id, result_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (trace_id, principal.user_id, query, machine_id, asset_id, result_json, _utc_now_iso()),
    )
    conn.commit()
    row_id = int(cur.lastrowid)
    audit(
        conn,
        principal,
        "log_chat",
        f"trace:{trace_id}",
        {"machine_id": machine_id, "asset_id": asset_id},
    )
    return row_id


def list_for_user(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Return recent chat runs for `principal`, enforcing `chat:ask`."""
    require(principal, "chat:ask")
    assert principal is not None
    rows = conn.execute(
        """
        SELECT id, trace_id, user_id, query, machine_id, asset_id, result_json, created_at
        FROM chat_log
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (principal.user_id, limit),
    ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        try:
            item["result"] = json.loads(item["result_json"])
        except Exception:
            item["result"] = {}
        out.append(item)
    return out
