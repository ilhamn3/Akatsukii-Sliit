"""Worker submissions: Submit Knowledge form -> A2 extraction -> A3 validation -> Review Queue.

This is Pipeline A as it already exists; the portal only records who submitted what
(`submissions` in `portal.sqlite3`) so the Worker can follow it and the reviewer service
can block self-approval. Nothing here writes to the KnowledgeStore: publishing happens only
when a reviewer approves (services/review.py -> ReviewQueue.approve).

Status is computed, never stored twice: `extraction_status` only records whether A2/A3
produced a queue item; review status comes from the queue item and the open claims.
"Unseen decision" notifications compare queue decision times with the last time the Worker
opened My Submissions, recorded as a `submissions_seen` row in `portal_audit`.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import sqlite3
from typing import Any, Dict, List, Optional
import uuid

from project.portal import text_capture
from project.portal.auth import Principal
from project.portal.db import audit
from project.portal.rbac import AuthorizationError, require
from project.portal.services import review

EXTRACTION_STATUSES = ("pending", "extracted", "failed")
# status_of() values (contract with the other portal pages).
STATUS_OF = ("extracting", "extraction_failed", "pending_review", "approved", "rejected")
# my_submissions() display values.
DISPLAY = ("extracting", "extraction_failed", "pending", "under_review", "approved", "rejected", "resubmitted")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the `submissions` table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            capture_id TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            queue_item_id TEXT,
            previous_submission_id INTEGER REFERENCES submissions(id),
            form_json TEXT NOT NULL,
            extraction_status TEXT NOT NULL CHECK (extraction_status IN ('pending', 'extracted', 'failed')),
            extraction_error TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_submissions_user ON submissions(user_id, created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_submissions_item ON submissions(queue_item_id)")


def machine_types() -> List[str]:
    """Machine types the form offers (from the entity catalogue)."""
    return text_capture.machine_types()


# ----------------------------------------------------------------- Pipeline A run

def _extraction_client(clean: Dict[str, Any], capture):
    """FakeLLM with the canned form extraction when FACTORY_FAKE_LLM=1, else the configured LLM."""
    if os.getenv("FACTORY_FAKE_LLM") == "1":
        from project.core.llm import FakeLLM

        return FakeLLM(canned_response=text_capture.canned_extraction(clean, capture))
    return None  # ExtractionAgent uses get_llm_client().


def _run_pipeline_a(capture, clean, *, queue, store, llm_client=None) -> Dict[str, Any]:
    """A2 then A3 on the capture. Returns {review_item_id, error}."""
    from project.agents.a2_extraction import ExtractionAgent
    from project.agents.a3_validation import ValidationAgent
    from project.core.state import create_initial_state

    trace_id = f"TR-PORTAL-SUB-{uuid.uuid4().hex[:8].upper()}"
    state = create_initial_state("", machine_type=clean["machine_type"], machine_id=clean["machine_id"],
                                 trace_id=trace_id)
    state["capture_result"] = capture.model_dump(mode="json")
    client = llm_client if llm_client is not None else _extraction_client(clean, capture)
    state = ExtractionAgent(llm_client=client).run(state)
    if state.get("draft_record") is None:
        return {"review_item_id": None, "trace_id": trace_id,
                "error": "; ".join(state.get("errors") or ["Extraction produced no draft"])[:500]}
    state = ValidationAgent(queue=queue, store=store).run(state)
    if not state.get("review_item_id"):
        return {"review_item_id": None, "trace_id": trace_id,
                "error": "; ".join(state.get("errors") or ["Validation produced no review item"])[:500]}
    return {"review_item_id": state["review_item_id"], "trace_id": trace_id, "error": None}


def submit(conn: sqlite3.Connection, principal: Optional[Principal], form: Dict[str, Any], *,
           previous_submission_id: Optional[int] = None, queue=None, store=None,
           llm_client=None) -> Dict[str, Any]:
    """Submit new knowledge. Runs A2 and A3 now (one LLM call) and returns the submission.

    Returns {id, queue_item_id, extraction_status, extraction_error, status}. A failed
    extraction is kept (status 'extraction_failed') so the Worker can see why.
    """
    require(principal, "submission:create")
    queue, store = review.pipeline(queue, store)
    clean = text_capture.normalize_form(form)
    capture = text_capture.text_to_capture(clean, submitter_id=principal.user_id)
    duplicate = conn.execute(
        "SELECT id FROM submissions WHERE user_id = ? AND source_hash = ? AND extraction_status != 'failed'",
        (principal.user_id, capture.source_sha256)).fetchone()
    if duplicate is not None:
        raise ValueError(f"You already submitted this exact report (submission {duplicate['id']})")
    cur = conn.execute(
        """INSERT INTO submissions (user_id, capture_id, source_hash, queue_item_id, previous_submission_id,
                                    form_json, extraction_status, extraction_error, created_at)
           VALUES (?, ?, ?, NULL, ?, ?, 'pending', NULL, ?)""",
        (principal.user_id, capture.capture_id, capture.source_sha256, previous_submission_id,
         json.dumps(clean, sort_keys=True, ensure_ascii=False), _now()))
    conn.commit()
    sub_id = int(cur.lastrowid)
    audit(conn, principal, "submission_create", f"submission:{sub_id}",
          {"capture_id": capture.capture_id, "previous_submission_id": previous_submission_id})
    try:
        result = _run_pipeline_a(capture, clean, queue=queue, store=store, llm_client=llm_client)
    except Exception as exc:  # Keep the row; show the reason instead of losing the submission.
        result = {"review_item_id": None, "trace_id": None, "error": f"{type(exc).__name__}: {exc}"[:500]}
    if result["review_item_id"]:
        conn.execute("UPDATE submissions SET queue_item_id = ?, extraction_status = 'extracted' WHERE id = ?",
                     (result["review_item_id"], sub_id))
    else:
        conn.execute("UPDATE submissions SET extraction_status = 'failed', extraction_error = ? WHERE id = ?",
                     (result["error"], sub_id))
    conn.commit()
    audit(conn, principal, "submission_extracted" if result["review_item_id"] else "submission_failed",
          f"submission:{sub_id}", {"queue_item_id": result["review_item_id"], "trace_id": result["trace_id"]})
    row = _row(conn, sub_id)
    return {"id": sub_id, "queue_item_id": row["queue_item_id"], "extraction_status": row["extraction_status"],
            "extraction_error": row["extraction_error"], "status": status_of(conn, sub_id, queue=queue)}


def resubmit(conn: sqlite3.Connection, principal: Optional[Principal], old_id: int, form: Dict[str, Any],
             **kwargs) -> Dict[str, Any]:
    """New submission linked to one of your rejected (or failed) submissions."""
    require(principal, "submission:create")
    old = _row(conn, old_id)
    if old is None or int(old["user_id"]) != principal.user_id:
        raise AuthorizationError("You can only resubmit your own submissions.")
    if conn.execute("SELECT 1 FROM submissions WHERE previous_submission_id = ?", (old_id,)).fetchone():
        raise ValueError(f"Submission {old_id} was already resubmitted")
    if status_of(conn, old_id, queue=kwargs.get("queue")) not in ("rejected", "extraction_failed"):
        raise ValueError("Only rejected or failed submissions can be resubmitted")
    return submit(conn, principal, form, previous_submission_id=old_id, **kwargs)


# ----------------------------------------------------------------- status (computed)

def _row(conn: sqlite3.Connection, sub_id: int):
    return conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()


def _queue_items(queue, rows) -> Dict[str, Any]:
    ids = {r["queue_item_id"] for r in rows if r["queue_item_id"]}
    if not ids:
        return {}
    return {i.item_id: i for i in queue.list_items(status=None, limit=100000) if i.item_id in ids}


def _status(row, item) -> str:
    if row["extraction_status"] == "failed":
        return "extraction_failed"
    if row["extraction_status"] == "pending" or not row["queue_item_id"]:
        return "extracting"
    if item is None:
        return "pending_review"  # Should not happen; the consistency check reports it.
    return {"pending": "pending_review", "approved": "approved", "rejected": "rejected"}[item.status]


def status_of(conn: sqlite3.Connection, submission_id: int, *, queue=None) -> str:
    """'extracting' | 'extraction_failed' | 'pending_review' | 'approved' | 'rejected'."""
    row = _row(conn, submission_id)
    if row is None:
        raise KeyError(f"Unknown submission {submission_id}")
    item = None
    if row["queue_item_id"]:
        queue, _ = review.pipeline(queue)
        item = queue.get(row["queue_item_id"])
    return _status(row, item)


def _display(row, item, claims, resubmitted_ids) -> str:
    status = _status(row, item)
    if status == "pending_review":
        return "under_review" if row["queue_item_id"] in claims else "pending"
    if status in ("rejected", "extraction_failed") and row["id"] in resubmitted_ids:
        return "resubmitted"
    return status


def _last_seen(conn: sqlite3.Connection, principal: Principal) -> Optional[str]:
    row = conn.execute("SELECT MAX(created_at) AS ts FROM portal_audit WHERE user_id = ? AND action = 'submissions_seen'",
                       (principal.user_id,)).fetchone()
    return row["ts"] if row else None


def my_submissions(conn: sqlite3.Connection, principal: Optional[Principal], *, queue=None) -> List[Dict[str, Any]]:
    """Your submissions, newest first, with computed status and the reviewer's decision."""
    require(principal, "submission:view_own")
    rows = conn.execute("SELECT * FROM submissions WHERE user_id = ? ORDER BY id DESC", (principal.user_id,)).fetchall()
    queue, _ = review.pipeline(queue)
    items = _queue_items(queue, rows)
    claims = review.open_claims(conn)
    children = {int(r["previous_submission_id"]): int(r["id"]) for r in conn.execute(
        "SELECT id, previous_submission_id FROM submissions WHERE previous_submission_id IS NOT NULL")}
    seen = _last_seen(conn, principal)
    out = []
    for row in rows:
        item = items.get(row["queue_item_id"])
        form = json.loads(row["form_json"])
        decided_at = item.decided_at.isoformat() if item and item.decided_at else None
        corrected: List[str] = []
        if item is not None and item.status == "approved":
            approved = [e for e in queue.events(item.item_id) if e["action"] == "APPROVED"]
            corrected = (approved[-1]["details"].get("reviewer_supplied_fields") or []) if approved else []
        out.append({
            "id": int(row["id"]),
            "created_at": row["created_at"],
            "machine_type": form.get("machine_type"),
            "machine_id": form.get("machine_id"),
            "title": form.get("root_cause") or (form.get("symptoms") or [None])[0] or (form.get("notes") or "")[:80],
            "status": _display(row, item, claims, children),
            "queue_item_id": row["queue_item_id"],
            "episode_id": item.episode_id if item is not None and item.status == "approved" else None,
            "decided_by": item.decided_by if item is not None else None,
            "decided_at": decided_at,
            "reviewer_feedback": item.decision_note if item is not None else None,
            "corrected_fields": corrected,
            "extraction_error": row["extraction_error"],
            "previous_submission_id": row["previous_submission_id"],
            "resubmitted_as": children.get(int(row["id"])),
            "source_trace_id": form.get("source_trace_id"),
            "unseen": bool(decided_at and (seen is None or decided_at > seen)),
            "form": form,
        })
    return out


def unseen_decisions(conn: sqlite3.Connection, principal: Optional[Principal], *, queue=None) -> List[Dict[str, Any]]:
    """Decisions on your submissions since you last opened My Submissions."""
    return [s for s in my_submissions(conn, principal, queue=queue) if s["unseen"]]


def mark_seen(conn: sqlite3.Connection, principal: Optional[Principal]) -> None:
    """Record that you have seen your decisions (a `portal_audit` row, no extra table)."""
    require(principal, "submission:view_own")
    audit(conn, principal, "submissions_seen", f"user:{principal.user_id}")


# ----------------------------------------------------------------- reviewer-side lookups

def submitter_for_item(conn: sqlite3.Connection, item_id: str) -> Optional[Dict[str, Any]]:
    """{submission_id, user_id, username, previous_submission_id, source_trace_id, created_at} or None."""
    row = conn.execute(
        """SELECT s.id, s.user_id, u.username, s.previous_submission_id, s.form_json, s.created_at
           FROM submissions s JOIN users u ON u.id = s.user_id
           WHERE s.queue_item_id = ? ORDER BY s.id LIMIT 1""", (item_id,)).fetchone()
    if row is None:
        return None
    return {"submission_id": int(row["id"]), "user_id": int(row["user_id"]), "username": row["username"],
            "previous_submission_id": row["previous_submission_id"], "created_at": row["created_at"],
            "source_trace_id": json.loads(row["form_json"]).get("source_trace_id")}


def submitters_by_item(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """{queue_item_id: submitter} for every submission that reached the queue."""
    out: Dict[str, Dict[str, Any]] = {}
    for row in conn.execute(
            """SELECT s.id, s.user_id, u.username, s.queue_item_id FROM submissions s JOIN users u ON u.id = s.user_id
               WHERE s.queue_item_id IS NOT NULL ORDER BY s.id"""):
        out.setdefault(row["queue_item_id"], {"submission_id": int(row["id"]), "user_id": int(row["user_id"]),
                                               "username": row["username"]})
    return out


def submission_brief(conn: sqlite3.Connection, sub_id: int, *, queue=None) -> Optional[Dict[str, Any]]:
    """An earlier submission as the reviewer sees it: status and the decision note."""
    row = _row(conn, sub_id)
    if row is None:
        return None
    item = None
    if row["queue_item_id"]:
        queue, _ = review.pipeline(queue)
        item = queue.get(row["queue_item_id"])
    return {"id": sub_id, "queue_item_id": row["queue_item_id"], "status": _status(row, item),
            "decision_note": item.decision_note if item is not None else None,
            "decided_by": item.decided_by if item is not None else None, "created_at": row["created_at"]}
