"""Comprehensive RBAC role-matrix, page-gate, service-permission, and XSS/markdown safety tests."""

from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from project.portal.auth import Principal, create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.rbac import ROLE_PERMISSIONS, AuthorizationError
from project.portal.services import (
    admin_stats,
    chat_log,
    dashboard,
    feedback,
    issues,
    knowledge,
    monitoring,
    review,
    submissions,
    users,
)
from project.store.knowledge_store import KnowledgeStore
from project.store.review_queue import ReviewQueue
from project.ui.app import pages_for_principal
from tests.validation_helpers import HashEmbedder

UI_DIR = Path(__file__).resolve().parents[2] / "project" / "ui"
PAGES_DIR = UI_DIR / "pages"

# Every page script mapped to its expected permitted roles
PAGE_ROLE_MATRIX = {
    UI_DIR / "chat_page.py": {"Worker"},
    PAGES_DIR / "0_Worker_Dashboard.py": {"Worker"},
    PAGES_DIR / "8_Knowledge_Search.py": {"Worker", "Reviewer", "Admin"},
    PAGES_DIR / "10_My_Reports.py": {"Worker"},
    PAGES_DIR / "13_Submit_Knowledge.py": {"Worker"},
    PAGES_DIR / "14_My_Submissions.py": {"Worker"},
    PAGES_DIR / "15_Reviewer_Dashboard.py": {"Reviewer"},
    PAGES_DIR / "1_Review_Queue.py": {"Reviewer"},
    PAGES_DIR / "12_Review_History.py": {"Reviewer"},
    PAGES_DIR / "9_Approved_Knowledge.py": {"Reviewer"},
    PAGES_DIR / "11_Issues_Escalations.py": {"Reviewer"},
    PAGES_DIR / "2_Trace_Viewer.py": {"Admin"},
    PAGES_DIR / "3_Admin_Dashboard.py": {"Admin"},
    PAGES_DIR / "4_Users_Roles.py": {"Admin"},
    PAGES_DIR / "5_Agent_Safety_Monitor.py": {"Admin"},
    PAGES_DIR / "6_Audit_Log.py": {"Admin"},
    PAGES_DIR / "7_Settings.py": {"Admin"},
    PAGES_DIR / "12_Roadmap.py": {"Worker", "Reviewer", "Admin"},
}


class _MatrixEmbedder(HashEmbedder):
    def __init__(self, **kwargs):
        pass


def test_role_boundaries_in_rbac_definition():
    # 3. Admin has no review:claim/approve/reject; Reviewer has no admin:*; Worker has no review:* and no admin:*
    assert not any(p in ROLE_PERMISSIONS["Admin"] for p in ("review:claim", "review:approve", "review:reject"))
    assert not any(p.startswith("admin:") for p in ROLE_PERMISSIONS["Reviewer"])
    assert not any(p.startswith(("review:", "admin:")) for p in ROLE_PERMISSIONS["Worker"])


def test_navigation_titles_exact_per_role():
    w = Principal(1, "w", "Worker")
    r = Principal(2, "r", "Reviewer")
    a = Principal(3, "a", "Admin")
    with patch("project.ui.app.st.Page", side_effect=lambda path, **kw: kw["title"]):
        assert set(pages_for_principal(w)) == {
            "Worker Dashboard", "Chat", "Knowledge Search", "My Reports",
            "Submit Knowledge", "My Submissions", "Roadmap",
        }
        assert set(pages_for_principal(r)) == {
            "Reviewer Dashboard", "Review Queue", "Review History", "Approved Knowledge",
            "Issues & Escalations", "Roadmap",
        }
        assert set(pages_for_principal(a)) == {
            "Admin Dashboard", "Users & Roles", "Agent & Safety Monitor",
            "Audit Log", "Settings", "Trace Viewer", "Roadmap",
        }


@pytest.mark.parametrize("page_path", sorted(PAGE_ROLE_MATRIX.keys()), ids=lambda p: p.name)
@pytest.mark.parametrize("role", ["Worker", "Reviewer", "Admin"])
def test_every_page_enforces_role_directly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, page_path: Path, role: str
):
    portal_root = tmp_path / "portal-demo"
    store_root = tmp_path / "portal-store"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(store_root))
    monkeypatch.setenv("FACTORY_FAKE_LLM", "1")
    monkeypatch.setattr("project.store.embeddings.MiniLMEmbedder", _MatrixEmbedder)

    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        principal = create_user(conn, f"u_{role.lower()}", "pw-123456", role)
    finally:
        conn.close()

    permitted_roles = PAGE_ROLE_MATRIX[page_path]
    with patch("project.core.api._get_cached_graph", return_value=object()), \
         patch("project.core.trace.DEFAULT_LOG_PATH", tmp_path / "no_trace.jsonl"), \
         patch("project.portal.services.review.pipeline", return_value=(
             ReviewQueue(db_path=store_root / "review.sqlite3", store=KnowledgeStore(db_path=store_root / "store.sqlite3", embedder=_MatrixEmbedder())),
             KnowledgeStore(db_path=store_root / "store.sqlite3", embedder=_MatrixEmbedder()),
         )):
        app = AppTest.from_file(str(page_path), default_timeout=30)
        app.session_state["principal"] = principal
        app.run()
        if role in permitted_roles:
            assert not app.exception
            err_text = "\n".join(e.value for e in app.error)
            assert "does not have permission" not in err_text
        else:
            err_text = "\n".join(e.value for e in app.error)
            assert "does not have permission" in err_text


def test_service_permission_matrix_generated_from_rbac(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    portal_root = tmp_path / "portal-demo"
    store_root = tmp_path / "portal-store"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(store_root))
    monkeypatch.setenv("FACTORY_FAKE_LLM", "1")

    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        principals = {
            "Worker": create_user(conn, "mat_w", "pw-worker-1", "Worker"),
            "Reviewer": create_user(conn, "mat_r", "pw-review-1", "Reviewer"),
            "Admin": create_user(conn, "mat_a", "pw-admin-1", "Admin"),
        }
        chat_log.log_chat(conn, principals["Worker"], trace_id="TR-MAT-1", query="q", result={})
        store = KnowledgeStore(db_path=store_root / "store.sqlite3", embedder=_MatrixEmbedder())
        queue = ReviewQueue(db_path=store_root / "review.sqlite3", store=store)
        trace_log = tmp_path / "empty_trace.jsonl"
        trace_log.write_text("", encoding="utf-8")

        service_matrix = [
            ("chat_log.log_chat", "chat:ask", lambda p: chat_log.log_chat(conn, p, trace_id="TR-M2", query="q", result={})),
            ("chat_log.list_for_user", "chat:ask", lambda p: chat_log.list_for_user(conn, p)),
            ("dashboard.worker_dashboard", "chat:ask", lambda p: dashboard.worker_dashboard(conn, p)),
            ("feedback.submit_feedback", "feedback:submit", lambda p: feedback.submit_feedback(conn, p, trace_id="TR-NOPE", helpful=True)),
            ("submissions.submit", "submission:create", lambda p: submissions.submit(conn, p, {}, queue=queue, store=store)),
            ("submissions.my_submissions", "submission:view_own", lambda p: submissions.my_submissions(conn, p, queue=queue)),
            ("review.list_queue", "review:view", lambda p: review.list_queue(conn, p, queue=queue)),
            ("review.claim", "review:claim", lambda p: review.claim(conn, p, "REV-MISSING", queue=queue)),
            ("review.approve_with_corrections", "review:approve", lambda p: review.approve_with_corrections(conn, p, "REV-MISSING", {}, queue=queue, store=store)),
            ("review.reject", "review:reject", lambda p: review.reject(conn, p, "REV-MISSING", "bad reason", queue=queue)),
            ("review.history", "review:view", lambda p: review.history(conn, p, queue=queue)),
            ("knowledge.search", "knowledge:view", lambda p: knowledge.search(p, "belt", store=store)),
            ("issues.report_issue", "issue:report", lambda p: issues.report_issue(conn, p, "TR-MAT-1", "incorrect", "bad")),
            ("issues.my_reports", "issue:report", lambda p: issues.my_reports(conn, p)),
            ("issues.triage_list", "issue:triage", lambda p: issues.triage_list(conn, p)),
            ("issues.resolve", "issue:triage", lambda p: issues.resolve(conn, p, 9999, "ok reason")),
            ("issues.dismiss", "issue:triage", lambda p: issues.dismiss(conn, p, 9999, "ok reason")),
            ("monitoring.get_monitoring_stats", "admin:monitor", lambda p: monitoring.get_monitoring_stats(p, log_path=trace_log)),
            ("admin_stats.get_admin_dashboard", "admin:dashboard", lambda p: admin_stats.get_admin_dashboard(conn, p, store_db_path=store_root / "store.sqlite3", queue_db_path=store_root / "review.sqlite3")),
            ("admin_stats.list_audit_log", "admin:audit", lambda p: admin_stats.list_audit_log(conn, p)),
            ("admin_stats.get_settings_info", "admin:settings", lambda p: admin_stats.get_settings_info(p)),
            ("users.list_users", "admin:users", lambda p: users.list_users(conn, p)),
        ]

        for fn_name, perm, caller in service_matrix:
            for role, principal in principals.items():
                allowed = perm in ROLE_PERMISSIONS[role]
                if allowed:
                    try:
                        caller(principal)
                    except AuthorizationError as exc:
                        pytest.fail(f"{fn_name} raised AuthorizationError for allowed role {role} ({perm}): {exc}")
                    except (ValueError, KeyError, FileNotFoundError):
                        pass  # Domain validation after RBAC pass is expected for dummy IDs
                else:
                    with pytest.raises(AuthorizationError, match="does not have permission"):
                        caller(principal)
    finally:
        conn.close()


def test_user_written_text_escaped_and_no_unescaped_st_markdown(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    # 5a. Static check: no st.markdown(f"...{...}...") without _esc() in project/ui/*.py
    for py_file in sorted(UI_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "markdown":
                if node.args and isinstance(node.args[0], ast.JoinedStr):
                    src_seg = ast.get_source_segment(py_file.read_text(encoding="utf-8"), node) or ""
                    # Allow only _esc(...) or static section['label'] / step numbers
                    for val in node.args[0].values:
                        if isinstance(val, ast.FormattedValue):
                            expr_src = ast.get_source_segment(py_file.read_text(encoding="utf-8"), val.value) or ""
                            assert (
                                expr_src.startswith(("_esc(", "esc(", "chip("))
                                or expr_src in {
                                    "num", "inst", "fault", "conf", "cit_str",
                                    "section['label']", "idx + 1",
                                    "safe_accent", "cap_html", "right_html",
                                }
                            ), f"Potentially unescaped f-string in st.markdown in {py_file.name}: {src_seg}"

    # 5b. Runtime AppTest check with malicious markdown/HTML payload
    payload = '<script>alert(1)</script> **bold** [x](http://y)'
    portal_root = tmp_path / "portal-demo"
    store_root = tmp_path / "portal-store"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(store_root))
    monkeypatch.setenv("FACTORY_FAKE_LLM", "1")

    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        worker = create_user(conn, "xss_w", "pw-worker-1", "Worker")
        chat_log.log_chat(conn, worker, trace_id="TR-XSS-1", query=payload, result={})
        issues.report_issue(conn, worker, "TR-XSS-1", "incorrect", payload)
        store = KnowledgeStore(db_path=store_root / "store.sqlite3", embedder=_MatrixEmbedder())
        queue = ReviewQueue(db_path=store_root / "review.sqlite3", store=store)
        submissions.submit(
            conn,
            worker,
            {
                "machine_type": "cnc_lathe",
                "machine_id": "CNC-XSS-1",
                "symptoms": [payload],
                "root_cause": payload,
                "steps": ["Lock out machine"],
                "outcome": "worked",
            },
            queue=queue,
            store=store,
        )
    finally:
        conn.close()

    with patch("project.core.api._get_cached_graph", return_value=object()), \
         patch("project.portal.services.review.pipeline", return_value=(queue, store)):
        chat_app = AppTest.from_file(str(UI_DIR / "chat_page.py"), default_timeout=30)
        chat_app.session_state["principal"] = worker
        chat_app.run()
        assert not chat_app.exception
        assert any(payload in t.value for t in chat_app.sidebar.text)
        assert not any("<script>" in m.value for m in chat_app.markdown)

        sub_app = AppTest.from_file(str(PAGES_DIR / "14_My_Submissions.py"), default_timeout=30)
        sub_app.session_state["principal"] = worker
        sub_app.run()
        assert not sub_app.exception
        assert not any("<script>" in m.value for m in sub_app.markdown)

        rep_app = AppTest.from_file(str(PAGES_DIR / "10_My_Reports.py"), default_timeout=30)
        rep_app.session_state["principal"] = worker
        rep_app.run()
        assert not rep_app.exception
        assert any(payload in t.value for t in rep_app.text)
        assert not any("<script>" in m.value for m in rep_app.markdown)
