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

        # Fake store & queue projection objects
        class _Ep:
            def __init__(self, eid, vb, mid=None):
                self.episode_id = eid
                self.verified_by = vb
                self.machine_id = mid

        class _Item:
            def __init__(self, iid, eid, status):
                self.item_id = iid
                self.episode_id = eid
                self.status = status

        class _FakeStore:
            def __init__(self, **kw):
                pass

            def projection(self, **kw):
                return type("P", (), {
                    "episodes": [
                        _Ep("EP-1", "synthetic-generator (not human-reviewed)", "CNC-01"),
                        _Ep("EP-2", "reviewer:r1", "PRESS-02"),
                        _Ep("EP-3", "unknown", None),
                    ]
                })()

        class _FakeQueue:
            def __init__(self, **kw):
                pass

            def list_items(self, *, status=None, limit=100):
                items = [
                    _Item("REV-1", "EP-2", "approved"),
                    _Item("REV-2", "EP-MISSING", "approved"),
                    _Item("REV-3", None, "pending"),
                ]
                return [i for i in items if status is None or i.status == status]

        with patch("project.store.knowledge_store.KnowledgeStore", _FakeStore), \
             patch("project.store.review_queue.ReviewQueue", _FakeQueue):
            dash = admin_stats.get_admin_dashboard(conn, admin)
            assert dash["users_by_role"]["Admin"] == 1
            assert dash["users_by_role"]["Worker"] == 1
            assert dash["knowledge"]["seeded"] == 1
            assert dash["knowledge"]["reviewer_approved"] == 1
            assert dash["pending_reviews"]["pending_count"] == 1
            assert "CNC-01" in dash["machines"]["assets"]

            report = admin_stats.run_consistency_check(admin)
            assert report["ok"] is False
            assert len(report["approved_missing_store"]) == 1
            assert report["approved_missing_store"][0]["episode_id"] == "EP-MISSING"
            assert len(report["invalid_provenance"]) == 1
            assert report["invalid_provenance"][0]["episode_id"] == "EP-3"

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
