"""Issue reports and escalation status (`issue_reports`, `escalation_status` in `portal.sqlite3`).

A Worker reports a chat answer as incorrect or unsafe; the report stores a snapshot of that
answer (final answer, evidence, safety warnings) copied from the Worker's own `chat_log` row, so
the Reviewer sees exactly what the Worker saw. Reviewers triage reports (unsafe first) and resolve
or dismiss them; a reason is always required.

Escalation tickets are written by A8 to `logs/escalations.jsonl`. This module only **reads** that
file. Ticket IDs there are not unique, so a ticket is identified by
(ticket_id, trace_id, timestamp). A Reviewer's decision on a ticket is stored in
`escalation_status`; a ticket with no row is open.

Reports and escalation decisions are stored for human review only. They are never read by the
KnowledgeStore, retrieval or the benchmark, and they do not change any answer.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from project.portal.auth import Principal
from project.portal.db import audit
from project.portal.rbac import require

ISSUE_KINDS = ("incorrect", "unsafe")
ISSUE_STATUSES = ("open", "resolved", "dismissed")
ESCALATION_DECISIONS = ("acknowledged", "resolved", "dismissed")
ESCALATIONS_LOG_PATH = Path("logs/escalations.jsonl")

# Fields of the run_query result kept as the answer snapshot (trace_events are left out: they are
# large, and the trace itself is in the audit log).
SNAPSHOT_KEYS = ("final_answer", "evidence", "refusal", "escalation_ticket_id", "flags")

EscalationKey = Tuple[str, str, str]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create `issue_reports` and `escalation_status`. Foreign keys only to users(id)."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS issue_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trace_id TEXT NOT NULL,
            chat_log_id INTEGER NOT NULL,
            reporter_id INTEGER NOT NULL REFERENCES users(id),
            kind TEXT NOT NULL CHECK (kind IN ('incorrect', 'unsafe')),
            text TEXT NOT NULL CHECK (length(trim(text)) > 0),
            answer_snapshot_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'dismissed')),
            resolution_reason TEXT,
            resolved_by INTEGER REFERENCES users(id),
            resolved_at TEXT,
            created_at TEXT NOT NULL,
            CHECK (
                status = 'open'
                OR (resolution_reason IS NOT NULL AND length(trim(resolution_reason)) > 0
                    AND resolved_by IS NOT NULL AND resolved_at IS NOT NULL)
            )
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_issue_reports_status_kind ON issue_reports (status, kind)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS escalation_status (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT NOT NULL,
            trace_id TEXT NOT NULL,
            ticket_timestamp TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('acknowledged', 'resolved', 'dismissed')),
            reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
            decided_by INTEGER NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (ticket_id, trace_id, ticket_timestamp)
        )
        """
    )


# ---------- issue reports ----------

def _clean(text: Optional[str], what: str) -> str:
    value = (text or "").strip()
    if not value:
        raise ValueError(f"{what} is required.")
    return value


def _row_to_report(row: sqlite3.Row) -> Dict[str, Any]:
    item = dict(row)
    try:
        item["answer_snapshot"] = json.loads(item.pop("answer_snapshot_json"))
    except Exception:
        item["answer_snapshot"] = {}
    return item


def report_issue(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    trace_id: str,
    kind: str,
    text: str,
) -> int:
    """Report the Worker's own chat answer `trace_id` as incorrect or unsafe. Returns the report id.

    The answer snapshot is copied from the reporter's latest `chat_log` row for that trace, so a
    Worker can only report an answer they actually received.
    """
    require(principal, "issue:report")
    assert principal is not None
    if kind not in ISSUE_KINDS:
        raise ValueError(f"Invalid kind '{kind}'. Expected one of {ISSUE_KINDS}.")
    body = _clean(text, "Report text")
    chat = conn.execute(
        "SELECT id, query, machine_id, asset_id, result_json FROM chat_log "
        "WHERE trace_id = ? AND user_id = ? ORDER BY id DESC LIMIT 1",
        (trace_id, principal.user_id),
    ).fetchone()
    if chat is None:
        raise ValueError(f"Unknown trace_id '{trace_id}' for user '{principal.username}'.")
    try:
        result = json.loads(chat["result_json"]) or {}
    except Exception:
        result = {}
    snapshot = {k: result.get(k) for k in SNAPSHOT_KEYS if isinstance(result, dict)}
    snapshot.update(query=chat["query"], machine_id=chat["machine_id"], asset_id=chat["asset_id"])
    cur = conn.execute(
        """
        INSERT INTO issue_reports (trace_id, chat_log_id, reporter_id, kind, text, answer_snapshot_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (trace_id, int(chat["id"]), principal.user_id, kind, body,
         json.dumps(snapshot, sort_keys=True, default=str), _utc_now_iso()),
    )
    conn.commit()
    report_id = int(cur.lastrowid)
    audit(conn, principal, "report_issue", f"issue:{report_id}", {"trace_id": trace_id, "kind": kind})
    return report_id


def my_reports(conn: sqlite3.Connection, principal: Optional[Principal], *, limit: int = 100) -> List[Dict[str, Any]]:
    """The Worker's own reports, newest first, with status and any resolution reason."""
    require(principal, "issue:report")
    assert principal is not None
    rows = conn.execute(
        "SELECT * FROM issue_reports WHERE reporter_id = ? ORDER BY id DESC LIMIT ?",
        (principal.user_id, limit),
    ).fetchall()
    return [_row_to_report(r) for r in rows]


def triage_list(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    status: Optional[str] = "open",
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Reports for the Reviewer: unsafe-instruction reports first, then oldest first.

    `status=None` returns every status.
    """
    require(principal, "issue:triage")
    if status is not None and status not in ISSUE_STATUSES:
        raise ValueError(f"Invalid status '{status}'. Expected one of {ISSUE_STATUSES}.")
    where, args = ("WHERE r.status = ?", [status]) if status else ("", [])
    rows = conn.execute(
        f"""
        SELECT r.*, u.username AS reporter_username
        FROM issue_reports r JOIN users u ON u.id = r.reporter_id
        {where}
        ORDER BY CASE r.kind WHEN 'unsafe' THEN 0 ELSE 1 END, r.created_at ASC, r.id ASC
        LIMIT ?
        """,
        (*args, limit),
    ).fetchall()
    return [_row_to_report(r) for r in rows]


def _close(conn: sqlite3.Connection, principal: Optional[Principal], report_id: int, reason: str, status: str) -> None:
    require(principal, "issue:triage")
    assert principal is not None
    why = _clean(reason, "A reason")
    row = conn.execute("SELECT status FROM issue_reports WHERE id = ?", (report_id,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown issue report {report_id}.")
    if row["status"] != "open":
        raise ValueError(f"Issue report {report_id} is already {row['status']}.")
    conn.execute(
        "UPDATE issue_reports SET status = ?, resolution_reason = ?, resolved_by = ?, resolved_at = ? WHERE id = ?",
        (status, why, principal.user_id, _utc_now_iso(), report_id),
    )
    conn.commit()
    audit(conn, principal, f"{'resolve' if status == 'resolved' else 'dismiss'}_issue", f"issue:{report_id}",
          {"reason": why})


def resolve(conn: sqlite3.Connection, principal: Optional[Principal], report_id: int, reason: str) -> None:
    """Mark an open report resolved. A non-empty reason is required."""
    _close(conn, principal, report_id, reason, "resolved")


def dismiss(conn: sqlite3.Connection, principal: Optional[Principal], report_id: int, reason: str) -> None:
    """Dismiss an open report. A non-empty reason is required."""
    _close(conn, principal, report_id, reason, "dismissed")


# ---------- escalation tickets (A8's log, read-only) ----------

def read_escalations(log_path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    """Parse `logs/escalations.jsonl` read-only. Malformed lines are skipped, not repaired."""
    path = Path(log_path) if log_path is not None else ESCALATIONS_LOG_PATH
    if not path.exists():
        return []
    tickets: List[Dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict) or not all(rec.get(k) for k in ("ticket_id", "trace_id", "timestamp")):
                continue
            tickets.append(rec)
    return tickets


def escalation_key(ticket: Dict[str, Any]) -> EscalationKey:
    return (str(ticket["ticket_id"]), str(ticket["trace_id"]), str(ticket["timestamp"]))


def list_escalations(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    log_path: Optional[Path | str] = None,
) -> List[Dict[str, Any]]:
    """A8's escalation tickets with the Reviewer decision joined in. Open tickets first, newest first."""
    require(principal, "issue:triage")
    decisions = {
        (r["ticket_id"], r["trace_id"], r["ticket_timestamp"]): dict(r)
        for r in conn.execute(
            "SELECT s.*, u.username AS decided_by_username FROM escalation_status s "
            "JOIN users u ON u.id = s.decided_by"
        ).fetchall()
    }
    out = []
    for t in read_escalations(log_path):
        d = decisions.get(escalation_key(t))
        out.append({
            **t,
            "status": d["status"] if d else "open",
            "reason": d["reason"] if d else None,
            "decided_by_username": d["decided_by_username"] if d else None,
            "decided_at": d["updated_at"] if d else None,
        })
    out.sort(key=lambda x: x["timestamp"], reverse=True)
    out.sort(key=lambda x: x["status"] != "open")
    return out


def set_escalation_status(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    ticket_id: str,
    trace_id: str,
    ticket_timestamp: str,
    status: str,
    reason: str,
    log_path: Optional[Path | str] = None,
) -> None:
    """Record a Reviewer decision for one ticket occurrence. A non-empty reason is required.

    The ticket must exist in the escalation log; the log itself is never modified.
    """
    require(principal, "issue:triage")
    assert principal is not None
    if status not in ESCALATION_DECISIONS:
        raise ValueError(f"Invalid status '{status}'. Expected one of {ESCALATION_DECISIONS}.")
    why = _clean(reason, "A reason")
    key = (ticket_id, trace_id, ticket_timestamp)
    if key not in {escalation_key(t) for t in read_escalations(log_path)}:
        raise ValueError(f"Unknown escalation ticket {key}.")
    now = _utc_now_iso()
    conn.execute(
        """
        INSERT INTO escalation_status (ticket_id, trace_id, ticket_timestamp, status, reason, decided_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (ticket_id, trace_id, ticket_timestamp)
        DO UPDATE SET status = excluded.status, reason = excluded.reason,
                      decided_by = excluded.decided_by, updated_at = excluded.updated_at
        """,
        (ticket_id, trace_id, ticket_timestamp, status, why, principal.user_id, now, now),
    )
    conn.commit()
    audit(conn, principal, f"escalation_{status}", f"escalation:{ticket_id}|{trace_id}|{ticket_timestamp}",
          {"reason": why})
