"""Reviewer service: queue listing, claims, approve/correct/reject, history, workload.

Decisions go through the existing `ReviewQueue.approve/reject` unchanged: the queue still
re-derives the record from the stored draft, refuses unresolved blocking issues, keeps the
original draft, records corrections and publishes through Agent 4. This module adds what
the queue cannot know: who submitted an item, who has claimed it, and the account the
reviewer is signed in with.

Rules enforced here (server side, before the queue is called):

* a decision needs an open claim held by the reviewer;
* a reviewer cannot claim or decide an item they submitted;
* the reviewer identity recorded in `verified_by` is the signed-in username.

Claims live in `portal.sqlite3` (`claims`). Submission status is computed from the queue
plus claims; nothing here stores a second status.

Known gap: `python -m project.store.review_queue approve` (command line) skips these checks.
It is an operator tool.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import statistics
import threading
from typing import Any, Dict, List, Optional, Tuple
import uuid

from project.portal.auth import Principal
from project.portal.db import audit
from project.portal.rbac import AuthorizationError, require
from project.portal.storage import DEFAULT_BENCHMARK_STORE, DEFAULT_KNOWLEDGE_STORE, StorageGuardError

QUEUE_STATUSES = ("pending", "approved", "rejected")
SORTS = ("priority", "oldest", "newest", "confidence")
CLAIM_FILTERS = ("any", "mine", "unclaimed", "others")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the `claims` table: at most one open claim per queue item."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            queue_item_id TEXT NOT NULL,
            reviewer_id INTEGER NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL,
            released_at TEXT
        )
        """
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_claims_open ON claims(queue_item_id) WHERE released_at IS NULL"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_claims_reviewer ON claims(reviewer_id)")


# ----------------------------------------------------------------- pipeline (queue + store)

def _overlaps(candidate: Path, forbidden: Path) -> bool:
    a, b = candidate.resolve(), forbidden.resolve()
    return a == b or b in a.parents or a in b.parents


def assert_writable(store_path: Path, queue_path: Path) -> None:
    """Refuse to touch the benchmark store or the repo-local default store.

    Forbidden: `.local-data/store` (any `.local-data` folder, since the benchmark store sits
    beside the repository on some machines), `FACTORY_MEMORY_BENCHMARK_STORE`, and
    `.factory_memory`. Run the portal with FACTORY_MEMORY_STORAGE pointing at its own copy
    of the store (for example `.local-data/portal-knowledge`).
    """
    forbidden = [DEFAULT_BENCHMARK_STORE, DEFAULT_KNOWLEDGE_STORE]
    if os.getenv("FACTORY_MEMORY_BENCHMARK_STORE"):
        forbidden.append(Path(os.environ["FACTORY_MEMORY_BENCHMARK_STORE"]))
    for path in (Path(store_path), Path(queue_path)):
        folder = path.resolve().parent
        if folder.name == "store" and folder.parent.name == ".local-data":
            raise StorageGuardError(f"Refusing to use the benchmark store for portal reviews: {folder}")
        for blocked in forbidden:
            if _overlaps(folder, Path(blocked)):
                raise StorageGuardError(
                    f"Refusing to use {folder} for portal reviews (overlaps {Path(blocked).resolve()}). "
                    "Set FACTORY_MEMORY_STORAGE to the portal's own store copy.")


_PIPELINE: Dict[str, Tuple[Any, Any]] = {}
_PIPELINE_LOCK = threading.Lock()


def _default_pipeline():
    """(ReviewQueue, KnowledgeStore) at FACTORY_MEMORY_STORAGE, the store the chat answers from."""
    from project.store.embeddings import storage_root

    root = str(Path(storage_root()).resolve())
    with _PIPELINE_LOCK:
        if root not in _PIPELINE:
            from project.store.knowledge_store import KnowledgeStore
            from project.store.review_queue import ReviewQueue

            store_path = Path(root) / "store" / "repairs.sqlite3"
            queue_path = Path(root) / "review" / "review_queue.sqlite3"
            assert_writable(store_path, queue_path)
            store = KnowledgeStore(db_path=store_path)
            _PIPELINE[root] = (ReviewQueue(db_path=queue_path, store=store), store)
        return _PIPELINE[root]


def pipeline(queue=None, store=None):
    """Resolve the queue and store to use; injected ones (tests) are guarded too."""
    if queue is None:
        queue, default_store = _default_pipeline()
        store = store or default_store
    if store is None:
        store = queue.store
    store_path = store.db.path if store is not None else queue.path
    assert_writable(store_path, queue.path)
    return queue, store


def _trace(kind: str) -> str:
    return f"TR-PORTAL-REVIEW-{kind}-{uuid.uuid4().hex[:8].upper()}"


# ----------------------------------------------------------------- claims and submitters

def _user_names(conn: sqlite3.Connection) -> Dict[int, str]:
    return {int(r["id"]): str(r["username"]) for r in conn.execute("SELECT id, username FROM users")}


def open_claims(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """{queue_item_id: {reviewer_id, reviewer, since}} for every open claim."""
    names = _user_names(conn)
    return {
        r["queue_item_id"]: {"reviewer_id": int(r["reviewer_id"]), "reviewer": names.get(int(r["reviewer_id"])),
                             "since": r["created_at"]}
        for r in conn.execute("SELECT queue_item_id, reviewer_id, created_at FROM claims WHERE released_at IS NULL")
    }


def _submitter(conn: sqlite3.Connection, item_id: str) -> Optional[Dict[str, Any]]:
    from project.portal.services import submissions

    return submissions.submitter_for_item(conn, item_id)


def _own_item(conn: sqlite3.Connection, principal: Principal, item_id: str) -> bool:
    sub = _submitter(conn, item_id)
    return sub is not None and int(sub["user_id"]) == int(principal.user_id)


def _get_pending(queue, item_id: str):
    item = queue.get(item_id)
    if item is None:
        raise KeyError(f"Unknown review item {item_id}")
    if item.status != "pending":
        raise ValueError(f"Review item {item_id} is already {item.status}")
    return item


def claim(conn: sqlite3.Connection, principal: Optional[Principal], item_id: str, *, queue=None) -> Dict[str, Any]:
    """Claim a pending item for review. Idempotent for the holder; refused if someone else holds it."""
    require(principal, "review:claim")
    queue, _ = pipeline(queue)
    _get_pending(queue, item_id)
    if _own_item(conn, principal, item_id):
        raise AuthorizationError("You cannot review your own submission.")
    held = open_claims(conn).get(item_id)
    if held is not None:
        if held["reviewer_id"] == principal.user_id:
            return {"queue_item_id": item_id, **held}
        raise ValueError(f"Review item {item_id} is already claimed by {held['reviewer']}")
    try:
        conn.execute("INSERT INTO claims (queue_item_id, reviewer_id, created_at) VALUES (?, ?, ?)",
                     (item_id, principal.user_id, _now()))
        conn.commit()
    except sqlite3.IntegrityError as exc:  # Lost a race with another reviewer.
        conn.rollback()
        raise ValueError(f"Review item {item_id} was just claimed by another reviewer") from exc
    audit(conn, principal, "review_claim", f"queue_item:{item_id}")
    return {"queue_item_id": item_id, **open_claims(conn)[item_id]}


def _close_claim(conn: sqlite3.Connection, item_id: str, reviewer_id: int) -> None:
    conn.execute("UPDATE claims SET released_at = ? WHERE queue_item_id = ? AND reviewer_id = ? AND released_at IS NULL",
                 (_now(), item_id, reviewer_id))
    conn.commit()


def release(conn: sqlite3.Connection, principal: Optional[Principal], item_id: str) -> None:
    """Release your own open claim without deciding."""
    require(principal, "review:claim")
    held = open_claims(conn).get(item_id)
    if held is None or held["reviewer_id"] != principal.user_id:
        raise ValueError(f"You do not hold a claim on {item_id}")
    _close_claim(conn, item_id, principal.user_id)
    audit(conn, principal, "review_release", f"queue_item:{item_id}")


def _require_decider(conn: sqlite3.Connection, principal: Principal, item_id: str) -> None:
    if _own_item(conn, principal, item_id):
        raise AuthorizationError("You cannot review your own submission.")
    held = open_claims(conn).get(item_id)
    if held is None:
        raise ValueError(f"Claim review item {item_id} before deciding it")
    if held["reviewer_id"] != principal.user_id:
        raise AuthorizationError(f"Review item {item_id} is claimed by {held['reviewer']}")
    if principal.username.strip().casefold().startswith("synthetic"):
        # 'synthetic...' marks seeded records; a reviewer name must never look like one.
        raise AuthorizationError("This account name cannot be recorded as a reviewer.")


def approve_with_corrections(conn: sqlite3.Connection, principal: Optional[Principal], item_id: str,
                             corrections: Optional[Dict[str, Any]] = None, *, note: Optional[str] = None,
                             queue=None, store=None) -> Dict[str, Any]:
    """Approve (optionally with corrections) through `ReviewQueue.approve`; publishes to the store.

    Raises ReviewBlocked if blocking issues remain (the item stays pending and claimed).
    Returns the published VerifiedEpisode as JSON.
    """
    require(principal, "review:approve")
    queue, store = pipeline(queue, store)
    _require_decider(conn, principal, item_id)
    trace_id = _trace("APP")
    episode = queue.approve(item_id, reviewer=principal.username, trace_id=trace_id,
                            corrections=corrections or None, note=note)
    _close_claim(conn, item_id, principal.user_id)
    audit(conn, principal, "review_approve", f"queue_item:{item_id}",
          {"episode_id": episode.episode_id, "corrected_fields": sorted((corrections or {}).keys()),
           "trace_id": trace_id})
    return episode.model_dump(mode="json")


def reject(conn: sqlite3.Connection, principal: Optional[Principal], item_id: str, reason: str, *,
           queue=None) -> Dict[str, Any]:
    """Reject through `ReviewQueue.reject` (reason required). The rejected item stays for audit."""
    require(principal, "review:reject")
    if not isinstance(reason, str) or len(reason.strip()) < 3:
        raise ValueError("A rejection reason of at least 3 characters is required")
    queue, _ = pipeline(queue)
    _require_decider(conn, principal, item_id)
    trace_id = _trace("REJ")
    item = queue.reject(item_id, reviewer=principal.username, reason=reason.strip(), trace_id=trace_id)
    _close_claim(conn, item_id, principal.user_id)
    audit(conn, principal, "review_reject", f"queue_item:{item_id}", {"reason": reason.strip(), "trace_id": trace_id})
    return item.model_dump(mode="json")


# ----------------------------------------------------------------- listing and detail

def _summary(item, claims: Dict[str, Dict[str, Any]], submitters: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    ex = item.draft.extraction
    sub = submitters.get(item.item_id)
    return {
        "item_id": item.item_id,
        "status": item.status,
        "priority": item.priority,
        "confidence": item.confidence,
        "episode_id": item.episode_id,
        "machine_type": ex.machine_type.value if ex.machine_type else None,
        "machine_id": ex.machine_id.value if ex.machine_id else None,
        "title": (ex.root_cause.value if ex.root_cause else None) or (ex.symptoms[0].value if ex.symptoms else ""),
        "blocking": len(item.report.blocking),
        "created_at": item.created_at.isoformat(),
        "decided_by": item.decided_by,
        "decided_at": item.decided_at.isoformat() if item.decided_at else None,
        "decision_note": item.decision_note,
        "claimed_by": (claims.get(item.item_id) or {}).get("reviewer"),
        "submitted_by": sub["username"] if sub else None,
        "submission_id": sub["submission_id"] if sub else None,
    }


def _submitters(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    from project.portal.services import submissions

    return submissions.submitters_by_item(conn)


def list_queue(conn: sqlite3.Connection, principal: Optional[Principal], *, status: Optional[str] = "pending",
               priority: Optional[str] = None, machine: Optional[str] = None, claimed: str = "any",
               search: Optional[str] = None, sort: str = "priority", limit: int = 200,
               queue=None) -> List[Dict[str, Any]]:
    """Queue items as summaries. status None = all; claimed in any/mine/unclaimed/others."""
    require(principal, "review:view")
    if status is not None and status not in QUEUE_STATUSES:
        raise ValueError(f"status must be one of {QUEUE_STATUSES} or None")
    if claimed not in CLAIM_FILTERS or sort not in SORTS:
        raise ValueError(f"claimed must be one of {CLAIM_FILTERS}; sort one of {SORTS}")
    queue, _ = pipeline(queue)
    claims, subs = open_claims(conn), _submitters(conn)
    rows = [_summary(i, claims, subs) for i in queue.list_items(status=status, limit=10000)]
    needle = (search or "").strip().casefold()

    def keep(r):
        if priority and r["priority"] != priority:
            return False
        if machine and (r["machine_type"] or "") != machine:
            return False
        holder = r["claimed_by"]
        if claimed == "mine" and holder != principal.username:
            return False
        if claimed == "unclaimed" and holder is not None:
            return False
        if claimed == "others" and (holder is None or holder == principal.username):
            return False
        if needle and needle not in " ".join(str(r[k] or "") for k in
                                             ("item_id", "episode_id", "title", "machine_id", "submitted_by")).casefold():
            return False
        return True

    rows = [r for r in rows if keep(r)]
    if sort == "oldest":
        rows.sort(key=lambda r: r["created_at"])
    elif sort == "newest":
        rows.sort(key=lambda r: r["created_at"], reverse=True)
    elif sort == "confidence":
        rows.sort(key=lambda r: r["confidence"])
    return rows[:limit]  # "priority" keeps the queue's order: low confidence first, then oldest.


def editable_fields(item_json: Dict[str, Any]) -> Dict[str, Any]:
    """Current value of every correctable field, as the full-field editor shows it."""
    from project.agents.a3_validation import draft_fields
    from project.core.extraction_schemas import DraftRepairRecord

    fields = draft_fields(DraftRepairRecord.model_validate(item_json["draft"]))
    fields["steps"] = [s["description"] for s in fields["steps"]]
    return fields


def _target_keys(item_json: Dict[str, Any]) -> List[str]:
    from project.store import review_view as rv

    issues = (item_json.get("report") or {}).get("issues") or []
    return [t["key"] for t in rv.correction_targets(issues, item_json["draft"]["extraction"])]


def corrections_from_edits(item_json: Dict[str, Any], edits: Dict[str, Any]) -> Dict[str, Any]:
    """Corrections for `ReviewQueue.approve` from the editor's values.

    Changed fields are sent. Fields with a blocking issue are always sent when filled in
    (the reviewer has checked them), which is what resolves the issue in A3. Empty blocking
    fields are left out, so approval stays refused. Failed attempts are corrected child by
    child, or as a whole list when attempts were added or removed.
    """
    from project.portal.text_capture import ATTEMPT_CHILDREN, LIST_FIELDS, SCALAR_FIELDS

    current = editable_fields(item_json)
    targets = set(_target_keys(item_json))
    out: Dict[str, Any] = {}
    for key in SCALAR_FIELDS:
        if key not in edits:
            continue
        value = (edits[key] or "").strip() or None
        # A cleared required field is sent too: the queue then refuses it instead of
        # silently approving the old value.
        if value != current.get(key) or (key in targets and value):
            out[key] = value
    for key in LIST_FIELDS:
        if key not in edits:
            continue
        raw = edits[key]
        value = [v.strip() for v in (raw.splitlines() if isinstance(raw, str) else raw) if v and v.strip()]
        if value != current.get(key) or (key in targets and value):
            out[key] = value
    if "failed_attempts" in edits:
        edited = [{c: ((a.get(c) or "").strip() or None) for c in ATTEMPT_CHILDREN} for a in edits["failed_attempts"]]
        edited = [a for a in edited if any(a.values())]
        old = current.get("failed_attempts") or []
        if len(edited) != len(old):
            out["failed_attempts"] = edited
        else:
            for index, (new, before) in enumerate(zip(edited, old)):
                for child in ATTEMPT_CHILDREN:
                    key = f"failed_attempts.{index}.{child}"
                    if new[child] != before.get(child) or (key in targets and new[child]):
                        out[key] = new[child]
    return out


def unresolved_blocking(item_json: Dict[str, Any], corrections: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Blocking issues the given corrections would not resolve (same rule as A3 `resolved`)."""
    keys = list(corrections)
    issues = [i for i in (item_json.get("report") or {}).get("issues") or [] if i.get("severity") == "blocking"]
    return [i for i in issues if not (i.get("field_path") and any(
        i["field_path"] == k or i["field_path"].startswith(k + ".") for k in keys))]


def item_detail(conn: sqlite3.Connection, principal: Optional[Principal], item_id: str, *,
                queue=None) -> Optional[Dict[str, Any]]:
    """Everything the detail view shows: item, facts with quotes, issues, claim, submitter, events."""
    require(principal, "review:view")
    from project.portal.services import submissions
    from project.store import review_view as rv

    queue, _ = pipeline(queue)
    item = queue.get(item_id)
    if item is None:
        return None
    data = item.model_dump(mode="json")
    issues = data["report"].get("issues") or []
    sub = submissions.submitter_for_item(conn, item_id)
    previous = None
    if sub and sub.get("previous_submission_id"):
        previous = submissions.submission_brief(conn, int(sub["previous_submission_id"]), queue=queue)
    return {
        "item": data,
        "sections": rv.fact_sections(data["draft"]["extraction"]),
        "flags": rv.review_flags(data["draft"]),
        "confidence_label": rv.confidence_label(data),
        "blocking": [i for i in issues if i.get("severity") == "blocking"],
        "warnings": [i for i in issues if i.get("severity") == "warning"],
        "uncorrectable": rv.uncorrectable(issues),
        "targets": _target_keys(data),
        "fields": editable_fields(data),
        "claim": open_claims(conn).get(item_id),
        "submitter": sub,
        "previous_submission": previous,
        "is_own": bool(sub and int(sub["user_id"]) == int(principal.user_id)),
        "events": history(conn, principal, item_id=item_id, queue=queue),
    }


# ----------------------------------------------------------------- history, dashboard, workload

def _claim_events(conn: sqlite3.Connection, item_id: Optional[str] = None) -> List[Dict[str, Any]]:
    names = _user_names(conn)
    sql = "SELECT queue_item_id, reviewer_id, created_at, released_at FROM claims"
    rows = conn.execute(sql + (" WHERE queue_item_id = ?" if item_id else ""), (item_id,) if item_id else ())
    out = []
    for r in rows:
        who = names.get(int(r["reviewer_id"]), f"user {r['reviewer_id']}")
        out.append({"ts": r["created_at"], "item_id": r["queue_item_id"], "actor": who, "action": "CLAIMED",
                    "details": {}, "source": "portal"})
        if r["released_at"]:
            out.append({"ts": r["released_at"], "item_id": r["queue_item_id"], "actor": who,
                        "action": "CLAIM_CLOSED", "details": {}, "source": "portal"})
    return out


def history(conn: sqlite3.Connection, principal: Optional[Principal], *, item_id: Optional[str] = None,
            actor: Optional[str] = None, action: Optional[str] = None, limit: int = 500,
            queue=None) -> List[Dict[str, Any]]:
    """Queue decision events (`review_events`) plus claim events, newest first."""
    require(principal, "review:view")
    queue, _ = pipeline(queue)
    events = [{**{k: e[k] for k in ("ts", "item_id", "actor", "action", "details")}, "trace_id": e["trace_id"],
               "source": "queue"} for e in queue.events(item_id)]
    events += _claim_events(conn, item_id)
    if actor:
        events = [e for e in events if e["actor"] == actor]
    if action:
        events = [e for e in events if e["action"] == action]
    events.sort(key=lambda e: e["ts"], reverse=True)
    return events[:limit]


def _decisions(queue) -> List[Dict[str, Any]]:
    return [e for e in queue.events() if e["action"] in ("APPROVED", "REJECTED")]


def dashboard(conn: sqlite3.Connection, principal: Optional[Principal], *, queue=None) -> Dict[str, Any]:
    """Reviewer dashboard numbers, all from real queue timestamps and claims."""
    require(principal, "review:view")
    queue, _ = pipeline(queue)
    items = queue.list_items(status=None, limit=10000)
    decided = [i for i in items if i.decided_at is not None]
    durations = [(i.decided_at - i.created_at).total_seconds() for i in decided]
    mine = [e for e in _decisions(queue) if e["actor"] == principal.username]
    claims = open_claims(conn)
    return {
        "pending": sum(1 for i in items if i.status == "pending"),
        "claimed_by_me": sum(1 for c in claims.values() if c["reviewer_id"] == principal.user_id),
        "completed_by_me": len(mine),
        "approved": sum(1 for i in items if i.status == "approved"),
        "rejected": sum(1 for i in items if i.status == "rejected"),
        "median_decision_seconds": statistics.median(durations) if durations else None,
        "recent": [_summary(i, claims, _submitters(conn)) for i in
                   sorted(decided, key=lambda i: i.decided_at, reverse=True)[:10]],
    }


def workload(conn: sqlite3.Connection, principal: Optional[Principal] = None, *, queue=None) -> List[Dict[str, Any]]:
    """[{reviewer, open_claims, completed_decisions}] for every Reviewer account.

    Derived from `claims` and the queue's decision events (no extra table). If the queue
    cannot be opened (for example the storage guard refuses it), completed_decisions is None.
    """
    if principal is not None:
        require(principal, "admin:users")
    reviewers = [(int(r["id"]), str(r["username"])) for r in
                 conn.execute("SELECT id, username FROM users WHERE role = 'Reviewer' ORDER BY username")]
    open_counts: Dict[int, int] = {}
    for r in conn.execute("SELECT reviewer_id, COUNT(*) AS n FROM claims WHERE released_at IS NULL GROUP BY reviewer_id"):
        open_counts[int(r["reviewer_id"])] = int(r["n"])
    try:
        queue, _ = pipeline(queue)
        done: Optional[Dict[str, int]] = {}
        for e in _decisions(queue):
            done[e["actor"]] = done.get(e["actor"], 0) + 1
    except Exception:
        done = None
    return [{"reviewer": name, "open_claims": open_counts.get(uid, 0),
             "completed_decisions": None if done is None else done.get(name, 0)} for uid, name in reviewers]
