"""Headless navigation and login tests for project/ui/app.py."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from project.portal.auth import create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.storage import DEFAULT_BENCHMARK_STORE

ENTRY_PATH = Path(__file__).resolve().parents[2] / "project" / "ui" / "app.py"


def test_app_refuses_benchmark_store(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(DEFAULT_BENCHMARK_STORE))
    app = AppTest.from_file(str(ENTRY_PATH), default_timeout=30).run()
    err_text = "\n".join(e.value for e in app.error)
    assert "Refusing to start portal on store path" in err_text
    assert "setup_portal_demo.py" in err_text


def test_app_refuses_unset_or_default_knowledge_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(tmp_path / "portal-demo"))
    monkeypatch.delenv("FACTORY_MEMORY_STORAGE", raising=False)
    app = AppTest.from_file(str(ENTRY_PATH), default_timeout=30).run()
    err_text = "\n".join(e.value for e in app.error)
    assert "setup_portal_demo.py" in err_text


def test_login_and_role_based_navigation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    portal_root = tmp_path / "portal-demo"
    portal_store = tmp_path / "portal-store"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(portal_store))
    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        create_user(conn, "w1", "pw-worker", "Worker")
        create_user(conn, "r1", "pw-reviewer", "Reviewer")
        create_user(conn, "a1", "pw-admin", "Admin")
    finally:
        conn.close()

    # Unauthenticated user sees login form
    app = AppTest.from_file(str(ENTRY_PATH), default_timeout=30).run()
    assert not app.exception
    assert any("Factory Memory Portal" in t.value for t in app.title)

    # Worker logs in -> sees Chat only (and Chat renders with patched core_api)
    with patch("project.core.api._get_cached_graph", return_value=object()):
        app.text_input[0].set_value("w1")
        app.text_input[1].set_value("pw-worker")
        app.button[0].click().run()
        assert not app.exception
        sidebar_text = "\n".join(t.value for t in app.sidebar.text)
        assert "Signed in as w1 (Worker)" in sidebar_text

    # Verify pages_for_principal navigation titles for all 3 roles
    from project.portal.auth import Principal
    from project.ui.app import pages_for_principal

    w = Principal(1, "w1", "Worker")
    r = Principal(2, "r1", "Reviewer")
    a = Principal(3, "a1", "Admin")
    with patch("project.ui.app.st.Page", side_effect=lambda path, **kw: kw["title"]):
        assert pages_for_principal(w) == [
            "Worker Dashboard",
            "Chat",
            "Knowledge Search",
            "My Reports",
            "Submit Knowledge",
            "My Submissions",
            "Roadmap",
        ]
        assert pages_for_principal(r) == [
            "Reviewer Dashboard",
            "Review Queue",
            "Review History",
            "Approved Knowledge",
            "Issues & Escalations",
            "Roadmap",
        ]
        assert pages_for_principal(a) == [
            "Admin Dashboard",
            "Users & Roles",
            "Agent & Safety Monitor",
            "Audit Log",
            "Settings",
            "Trace Viewer",
            "Roadmap",
        ]
