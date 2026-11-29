"""End-to-end vertical-slice test for the Factory Memory Portal.

Path:
  1. Create Worker, Reviewer, Reviewer2, Admin; login each.
  2. Worker submits a repair text -> A2 extraction & A3 validation (FakeLLM) -> queue item ('pending_review').
  3. Worker cannot claim/approve; Admin cannot approve; self-submitter cannot claim/approve.
  4. Reviewer claims, corrects one field, approves -> status_of == 'approved'; Reviewer2 cannot claim.
  5. Worker asks a question through project.core.api (FakeLLM, temp store) -> cites new record
     (provenance 'reviewer-approved'); chat_log row exists.
  6. Admin: trace for that run is visible via monitoring/trace log, and audit log contains login,
     review_claim, review_approve entries.
  7. Benchmark/real store files are unchanged (SHA-256 manifest before and after).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict

import pytest

from project.core import api as core_api
from project.core.trace import DEFAULT_LOG_PATH, read_trace
from project.portal.auth import create_user, login
from project.portal.db import ensure_schema, get_portal_db
from project.portal.rbac import AuthorizationError
from project.portal.services import admin_stats, chat_log, monitoring, review, submissions
from project.store.knowledge_store import KnowledgeStore
from project.store.review_queue import ReviewQueue

ROOT = Path(__file__).resolve().parents[2]


def _dir_sha256_manifest(directory: Path) -> Dict[str, str]:
    if not directory.exists():
        return {}
    manifest: Dict[str, str] = {}
    for file_path in sorted(directory.rglob("*")):
        if file_path.is_file():
            h = hashlib.sha256()
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    h.update(chunk)
            manifest[file_path.relative_to(directory).as_posix()] = h.hexdigest()
    return manifest


def test_vertical_slice_end_to_end(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    # Hash any existing benchmark/real store directories before running
    bench_dir = ROOT / ".local-data" / "store"
    default_store_dir = ROOT / ".factory_memory"
    before_bench = _dir_sha256_manifest(bench_dir)
    before_default = _dir_sha256_manifest(default_store_dir)

    portal_root = tmp_path / "portal-demo"
    temp_store_root = tmp_path / "portal-store"
    trace_log = tmp_path / "audit_trace.jsonl"

    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(temp_store_root))
    monkeypatch.setenv("FACTORY_FAKE_LLM", "1")
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.setattr("project.core.trace.DEFAULT_LOG_PATH", trace_log)
    from project.core.trace import TraceLogger
    from tests.validation_helpers import HashEmbedder

    class _SliceEmbedder(HashEmbedder):
        def __init__(self, **kwargs):
            pass

    TraceLogger._instance = None
    core_api.clear_api_caches()
    monkeypatch.setattr("project.store.embeddings.MiniLMEmbedder", _SliceEmbedder)

    store_db = temp_store_root / "store" / "repairs.sqlite3"
    queue_db = temp_store_root / "review" / "review_queue.sqlite3"
    store = KnowledgeStore(db_path=store_db, embedder=_SliceEmbedder())
    queue = ReviewQueue(db_path=queue_db, store=store)

    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)

        # 1. Create Worker, Reviewer, Reviewer2, Admin; login each
        create_user(conn, "worker_s", "worker-pw-1", "Worker")
        create_user(conn, "reviewer_s", "reviewer-pw-1", "Reviewer")
        create_user(conn, "reviewer_s2", "reviewer-pw-2", "Reviewer")
        create_user(conn, "admin_s", "admin-pw-1", "Admin")
        # Also create a user who is both a submitter-capable Reviewer test via role swap or worker-reviewer check
        worker = login(conn, "worker_s", "worker-pw-1")
        reviewer = login(conn, "reviewer_s", "reviewer-pw-1")
        reviewer2 = login(conn, "reviewer_s2", "reviewer-pw-2")
        admin = login(conn, "admin_s", "admin-pw-1")

        # 2. Worker submits a repair text -> A2 & A3 run with FakeLLM -> queue item exists; status == 'pending_review'
        form = {
            "machine_type": "cnc_lathe",
            "machine_id": "CNC-SLICE-01",
            "symptoms": ["spindle chiller thermal alarm ALM-410"],
            "root_cause": "clogged spindle chiller filter",
            "steps": [
                "Lock out and tag out the CNC lathe main breaker.",
                "Drain the chiller reservoir and clean the clogged spindle chiller filter.",
                "Refill coolant and verify temperature stays normal.",
            ],
            "safety_warnings": ["LOTO main electrical supply before opening chiller housing."],
            "outcome": "worked",
        }
        sub = submissions.submit(conn, worker, form, queue=queue, store=store)
        assert sub["extraction_status"] == "extracted"
        assert sub["queue_item_id"] is not None
        item_id = sub["queue_item_id"]
        assert submissions.status_of(conn, sub["id"], queue=queue) == "pending_review"

        # 3. Worker cannot claim/approve; Admin cannot approve; self-submitter cannot approve own item
        with pytest.raises(AuthorizationError):
            review.claim(conn, worker, item_id, queue=queue)
        with pytest.raises(AuthorizationError):
            review.approve_with_corrections(conn, worker, item_id, {}, queue=queue, store=store)
        with pytest.raises(AuthorizationError):
            review.approve_with_corrections(conn, admin, item_id, {}, queue=queue, store=store)

        # Self-approval block: if submitter has Reviewer role (e.g. promoted), claiming/approving own item is blocked
        conn.execute("UPDATE users SET role = 'Reviewer' WHERE id = ?", (worker.user_id,))
        conn.commit()
        worker_as_rev = login(conn, "worker_s", "worker-pw-1")
        with pytest.raises(AuthorizationError, match="own submission"):
            review.claim(conn, worker_as_rev, item_id, queue=queue)
        conn.execute("UPDATE users SET role = 'Worker' WHERE id = ?", (worker.user_id,))
        conn.commit()
        worker = login(conn, "worker_s", "worker-pw-1")

        # 4. Reviewer claims, corrects one field, approves -> status_of == 'approved'; Reviewer2 cannot claim
        review.claim(conn, reviewer, item_id, queue=queue)
        with pytest.raises(ValueError, match="already claimed"):
            review.claim(conn, reviewer2, item_id, queue=queue)

        episode = review.approve_with_corrections(
            conn,
            reviewer,
            item_id,
            corrections={"root_cause": "clogged spindle chiller return filter"},
            note="Verified filter blockage description",
            queue=queue,
            store=store,
        )
        assert episode["verified_by"] == "reviewer_s"
        assert submissions.status_of(conn, sub["id"], queue=queue) == "approved"
        approved_ep_id = episode["episode_id"]

        # 5. Worker asks a question through project.core.api (FakeLLM + temp store) -> cites new record; chat_log row exists
        result = core_api.run_query(
            query="CNC lathe spindle chiller thermal alarm ALM-410",
            machine_type="cnc_lathe",
            worker_id=worker.username,
        )
        assert result["error"] is None
        cited_ep_ids = [ev.get("episode_id") for ev in (result.get("evidence") or [])]
        assert approved_ep_id in cited_ep_ids
        matching_ev = [ev for ev in result["evidence"] if ev.get("episode_id") == approved_ep_id][0]
        assert matching_ev["verified_by"] == "reviewer_s"
        assert not str(matching_ev["verified_by"]).startswith("synthetic-generator")

        trace_id = result["trace_id"]
        chat_log.log_chat(
            conn,
            worker,
            trace_id=trace_id,
            query="CNC lathe spindle chiller thermal alarm ALM-410",
            machine_id="cnc_lathe",
            result=result,
        )
        worker_chats = chat_log.list_for_user(conn, worker)
        assert any(c["trace_id"] == trace_id for c in worker_chats)

        # 6. Admin: trace visible via trace/monitoring and audit log contains login, review_claim, review_approve
        trace_events = read_trace(str(trace_log))
        assert any(e.get("trace_id") == trace_id for e in trace_events)
        monitoring.clear_monitoring_cache()
        mon = monitoring.get_monitoring_stats(admin, log_path=trace_log)
        assert mon["total_runs"] >= 1

        audit_actions = {r["action"] for r in admin_stats.list_audit_log(conn, admin, limit=50)}
        assert {"login", "review_claim", "review_approve"}.issubset(audit_actions)
    finally:
        conn.close()
        TraceLogger._instance = None
        core_api.clear_api_caches()

    # 7. Assert benchmark/real store files are unchanged
    assert _dir_sha256_manifest(bench_dir) == before_bench
    assert _dir_sha256_manifest(default_store_dir) == before_default
