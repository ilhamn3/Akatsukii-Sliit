"""Tests for Worker Dashboard, Roadmap, and Report unsafe answer."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from project.portal.auth import Principal, create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.rbac import AuthorizationError
from project.portal.services import chat_log, dashboard

DASHBOARD_PATH = Path(__file__).resolve().parents[2] / "project" / "ui" / "pages" / "0_Worker_Dashboard.py"
ROADMAP_PATH = Path(__file__).resolve().parents[2] / "project" / "ui" / "pages" / "12_Roadmap.py"
CHAT_PATH = Path(__file__).resolve().parents[2] / "project" / "ui" / "chat_page.py"


def test_worker_dashboard_service_and_missing_submissions_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import sys

    portal_root = tmp_path / "portal-demo"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    monkeypatch.setitem(sys.modules, "project.portal.services.submissions", None)
    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        worker = create_user(conn, "w_dash", "worker-pw1", "Worker")
        reviewer = create_user(conn, "r_dash", "reviewer-pw1", "Reviewer")
        chat_log.log_chat(conn, worker, trace_id="TR-D1", query="Belt slip", machine_id="air_compressor", result={})

        with pytest.raises(AuthorizationError):
            dashboard.worker_dashboard(conn, reviewer)

        data = dashboard.worker_dashboard(conn, worker)
        assert len(data["recent_chats"]) == 1
        assert data["submissions"]["status"] == "unavailable"
        assert data["submissions"]["message"] == "available after the submissions service lands"
        assert data["reports"]["status"] == "ok"
        assert data["reports"]["open_count"] == 0
    finally:
        conn.close()


def test_worker_dashboard_page_access_and_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import sys

    portal_root = tmp_path / "portal-demo"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    monkeypatch.setitem(sys.modules, "project.portal.services.submissions", None)
    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        worker = create_user(conn, "w_ui", "worker-pw1", "Worker")
    finally:
        conn.close()

    # Worker sees fallback text when submissions service is missing
    app = AppTest.from_file(str(DASHBOARD_PATH), default_timeout=30)
    app.session_state["principal"] = worker
    app.run()
    assert not app.exception
    info_text = "\n".join(i.value for i in app.info)
    assert "available after the submissions service lands" in info_text

    # Reviewer & Admin cannot open Worker Dashboard
    for role in ("Reviewer", "Admin"):
        denied = AppTest.from_file(str(DASHBOARD_PATH), default_timeout=30)
        denied.session_state["principal"] = Principal(99, f"u_{role}", role)
        denied.run()
        assert "does not have permission 'chat:ask'" in "\n".join(e.value for e in denied.error)


@pytest.mark.parametrize("role", ["Worker", "Reviewer", "Admin"])
def test_roadmap_visible_to_all_roles(role: str):
    app = AppTest.from_file(str(ROADMAP_PATH), default_timeout=30)
    app.session_state["principal"] = Principal(1, f"u_{role}", role)
    app.run()
    assert not app.exception
    text_all = "\n".join(t.value for t in app.text)
    assert "Single sign-on (st.login)" in text_all
    assert "Rejected: per-user permission editing (three fixed roles)" in text_all


def test_chat_page_report_unsafe_calls_report_issue(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    portal_root = tmp_path / "portal-demo"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        worker = create_user(conn, "w_unsafe", "worker-pw1", "Worker")
    finally:
        conn.close()

    fake_result = {
        "final_answer": {"diagnosed_cause": "fault", "steps": [], "safety_warnings": []},
        "evidence": [],
        "trace_id": "TR-UNSAFE-1",
        "trace_events": [],
        "clarification_needed": False,
        "flags": {"fake_llm": True, "stub": False, "llm_check": "performed"},
        "error": None,
    }

    with patch("project.core.api._get_cached_graph", return_value=object()), \
         patch("project.core.api.run_query", return_value=fake_result), \
         patch("project.portal.services.issues.report_issue") as mock_report:
        app = AppTest.from_file(str(CHAT_PATH), default_timeout=30)
        app.session_state["principal"] = worker
        app.run()
        app.chat_input[0].set_value("Bypass guard?").run()
        # The report box: choose Unsafe instruction and say what is wrong in the Worker's own words.
        prefix = "fb_1_TR-UNSAFE-1"
        app.radio(key=f"{prefix}_report_kind").set_value("unsafe")
        app.text_area(key=f"{prefix}_report_text").input("Tells me to bypass the guard").run()
        app.button(key=f"{prefix}_report").click().run()
        assert not app.exception
        mock_report.assert_called_once()
        assert mock_report.call_args.args[2] == "TR-UNSAFE-1"
        assert mock_report.call_args.args[3] == "unsafe"
        assert mock_report.call_args.args[4] == "Tells me to bypass the guard"  # not the question text
