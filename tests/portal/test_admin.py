"""Tests for Admin services (monitoring, admin_stats, consistency) and Admin pages."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from project.portal.auth import Principal, create_user
from project.portal.db import audit, ensure_schema, get_portal_db
from project.portal.rbac import AuthorizationError, require
from project.portal.services import admin_stats, monitoring

PAGES_DIR = Path(__file__).resolve().parents[2] / "project" / "ui" / "pages"
ADMIN_PAGES = [
    PAGES_DIR / "2_Trace_Viewer.py",
    PAGES_DIR / "3_Admin_Dashboard.py",
    PAGES_DIR / "4_Users_Roles.py",
    PAGES_DIR / "5_Agent_Safety_Monitor.py",
    PAGES_DIR / "6_Audit_Log.py",
    PAGES_DIR / "7_Settings.py",
]


def test_monitoring_filters_non_real_and_handles_empty(tmp_path: Path):
    monitoring.clear_monitoring_cache()
    admin = Principal(1, "adm", "Admin")
    worker = Principal(2, "wrk", "Worker")

    with pytest.raises(AuthorizationError):
        monitoring.get_monitoring_stats(worker, log_path=tmp_path / "missing.jsonl")

    empty_log = tmp_path / "empty.jsonl"
    empty_log.write_text("", encoding="utf-8")
    empty_stats = monitoring.get_monitoring_stats(admin, log_path=empty_log)
    assert empty_stats["has_data"] is False
    assert empty_stats["status_message"] == "no real runs yet"
    assert empty_stats["total_runs"] == 0

    mixed_log = tmp_path / "mixed.jsonl"
    events = [
        # Excluded: FakeLLM
        {"trace_id": "TR-UI-FAKE", "llm": "fake", "stub": False, "latency_ms": 10.0, "decision": "ABSTAIN"},
        # Excluded: test prefix
        {"trace_id": "TR-TEST-1", "llm": "gemini-3.5-flash-lite", "stub": False, "latency_ms": 20.0, "decision": "APPROVE"},
        # Excluded: stub
        {"trace_id": "TR-UI-STUB", "llm": "gemini-3.5-flash-lite", "stub": True, "latency_ms": 30.0, "decision": "APPROVE"},
        # Included real UI run 1 (veto + escalate)
        {"trace_id": "TR-UI-REAL-1", "llm": "gemini-3.5-flash-lite", "stub": False, "latency_ms": 100.0, "decision": "VETO", "output_data": {"escalated": True}},
        # Included real UI run 2 (abstain + degraded)
        {"trace_id": "TR-UI-REAL-2", "llm": "gemini-3.5-flash-lite", "stub": False, "latency_ms": 200.0, "decision": "ABSTAIN", "output_data": {"abstained": True, "llm_check": "skipped_429"}},
    ]
    mixed_log.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    stats = monitoring.get_monitoring_stats(admin, log_path=mixed_log)
    assert stats["has_data"] is True
    assert stats["total_runs"] == 2
    assert stats["abstained_count"] == 1
    assert stats["escalated_count"] == 1
    assert stats["vetoed_count"] == 1
    assert stats["degraded_count"] == 1
    assert stats["latency_p50_ms"] == 150.0
    assert stats["latency_max_ms"] == 200.0


def test_admin_stats_cards_audit_settings_and_consistency(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    portal_root = tmp_path / "portal-demo"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        admin = create_user(conn, "adm1", "admin-pw1", "Admin")
        worker = create_user(conn, "wrk1", "worker-pw1", "Worker")
        audit(conn, worker, "login", "user:wrk1")

        # Permission denials
        with pytest.raises(AuthorizationError):
            admin_stats.get_admin_dashboard(conn, worker)
        with pytest.raises(AuthorizationError):
            admin_stats.list_audit_log(conn, worker)
        with pytest.raises(AuthorizationError):
            admin_stats.get_settings_info(worker)
        with pytest.raises(AuthorizationError):
            admin_stats.run_consistency_check(worker)

        # A REAL store and queue in temp files (fakes hid the record.machine_id bug): two seeded
        # fixtures, one reviewer-approved and one 'unknown' episode; queue drift in both directions.
        from project.agents.a3_validation import validate_draft
        from project.store.knowledge_store import KnowledgeStore
        from project.store.models import VerifiedEpisode
        from project.store.review_queue import ReviewQueue
        from tests.validation_helpers import SHA_B, HashEmbedder, make_draft

        store_path = tmp_path / "knowledge" / "store" / "repairs.sqlite3"
        queue_path = tmp_path / "knowledge" / "review" / "queue.sqlite3"
        store = KnowledgeStore(store_path, embedder=HashEmbedder())
        raw = json.loads((Path(__file__).parents[1] / "fixtures" / "store" / "verified_episodes.json")
                         .read_text(encoding="utf-8"))
        for e in raw:
            store.put_verified(VerifiedEpisode.model_validate(e), trace_id="TR-TEST-SEED")
        for eid, who in (("EP-APPROVED", "r1"), ("EP-3", "unknown")):
            ep = json.loads(json.dumps(raw[0]))
            ep.update(episode_id=eid, verified_by=who)
            ep["record"].update(evidence_id=f"EV-{eid}", machine_id="CNC-01")
            store.put_verified(VerifiedEpisode.model_validate(ep), trace_id="TR-TEST-SEED")
        queue = ReviewQueue(queue_path, store=store)

        def enqueue(**kw):
            draft = make_draft(tmp_path, **kw)
            return queue.enqueue(draft, validate_draft(draft, trace_id="TR-T", queue=queue, store=store),
                                 trace_id="TR-T")

        missing = enqueue(complete=True)            # will be "approved" with no episode in the store
        stuck = enqueue(complete=True, sha=SHA_B)   # its episode will be in the store, item still pending
        enqueue(complete=True, sha="c" * 64)        # an ordinary pending item
        import sqlite3 as _sqlite3
        with _sqlite3.connect(queue_path) as qdb:
            qdb.execute("UPDATE review_items SET status='approved' WHERE item_id=?", (missing.item_id,))
        stuck_ep = json.loads(json.dumps(raw[0]))
        stuck_ep.update(episode_id=stuck.episode_id, verified_by="r1")
        stuck_ep["record"].update(evidence_id=f"EV-{stuck.episode_id[3:]}")
        store.put_verified(VerifiedEpisode.model_validate(stuck_ep), trace_id="TR-TEST-PARTIAL")

        with patch("project.store.knowledge_store.KnowledgeStore",
                   lambda db_path=None, **kw: KnowledgeStore(store_path, embedder=HashEmbedder())),              patch("project.store.review_queue.ReviewQueue",
                   lambda db_path=None, store=None, **kw: ReviewQueue(queue_path, store=store)):
            dash = admin_stats.get_admin_dashboard(conn, admin)
            assert dash["users_by_role"]["Admin"] == 1
            assert dash["users_by_role"]["Worker"] == 1
            assert dash["knowledge"]["seeded"] == 2          # 'synthetic-fixture-author', as Knowledge Search
            assert dash["knowledge"]["reviewer_approved"] == 2
            assert dash["knowledge"]["total"] == 5
            assert dash["pending_reviews"]["pending_count"] == 2
            assert dash["machines"]["machine_types"] == ["air_compressor", "cnc_lathe", "conveyor_line",
                                                         "hydraulic_press", "injection_moulding"]
            assert {"CNC-01", "SYN-CV-01", "SYN-AC-01"} <= set(dash["machines"]["assets"])

            report = admin_stats.run_consistency_check(admin)
            assert report["ok"] is False
            assert [r["item_id"] for r in report["approved_missing_store"]] == [missing.item_id]
            assert [r["episode_id"] for r in report["store_episode_not_approved"]] == [stuck.episode_id]
            assert [r["episode_id"] for r in report["invalid_provenance"]] == ["EP-3"]

        # Store/queue error -> card says unavailable instead of crashing
        with patch("project.store.knowledge_store.KnowledgeStore", side_effect=RuntimeError("db down")), \
             patch("project.store.review_queue.ReviewQueue", side_effect=RuntimeError("q down")):
            degraded_dash = admin_stats.get_admin_dashboard(conn, admin)
            assert degraded_dash["knowledge"]["status"] == "unavailable"
            assert degraded_dash["pending_reviews"]["status"] == "unavailable"

        # Audit log filters & settings
        filtered = admin_stats.list_audit_log(conn, admin, action="login", username="wrk1")
        assert len(filtered) == 1
        settings = admin_stats.get_settings_info(admin)
        assert settings["storage_root_name"] == "portal-demo"
        assert "api_key" not in settings
    finally:
        conn.close()


def test_admin_has_no_approval_rights():
    admin = Principal(1, "adm", "Admin")
    for perm in ("review:approve", "review:claim", "review:reject"):
        with pytest.raises(AuthorizationError):
            require(admin, perm)

    try:
        review_mod = importlib.import_module("project.portal.services.review")
        # Services are fn(conn, principal, ...) and check the permission first, so no
        # connection or queue is touched before the refusal.
        for fn_name, extra in (("approve_with_corrections", ()), ("claim", ()), ("reject", ("not accurate",))):
            fn = getattr(review_mod, fn_name, None)
            if callable(fn):
                with pytest.raises(AuthorizationError):
                    fn(None, admin, "REV-1", *extra)
    except ModuleNotFoundError:
        pass


@pytest.mark.parametrize("role", ["Worker", "Reviewer"])
@pytest.mark.parametrize("page_path", ADMIN_PAGES, ids=[p.name for p in ADMIN_PAGES])
def test_non_admin_cannot_open_admin_pages(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, role: str, page_path: Path):
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(tmp_path / "portal-demo"))
    app = AppTest.from_file(str(page_path), default_timeout=30)
    app.session_state["principal"] = Principal(9, f"u_{role}", role)
    app.run()
    err_text = "\n".join(e.value for e in app.error)
    assert "does not have permission" in err_text


@pytest.mark.parametrize("page_path", ADMIN_PAGES, ids=[p.name for p in ADMIN_PAGES])
def test_admin_can_open_all_admin_pages(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, page_path: Path):
    portal_root = tmp_path / "portal-demo"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        admin = create_user(conn, "adm_ui", "admin-pw1", "Admin")
    finally:
        conn.close()

    with patch("project.core.trace.DEFAULT_LOG_PATH", tmp_path / "no_trace.jsonl"), \
         patch("project.store.knowledge_store.KnowledgeStore", side_effect=RuntimeError("offline")), \
         patch("project.store.review_queue.ReviewQueue", side_effect=RuntimeError("offline")):
        app = AppTest.from_file(str(page_path), default_timeout=30)
        app.session_state["principal"] = admin
        app.run()
        assert not app.exception
