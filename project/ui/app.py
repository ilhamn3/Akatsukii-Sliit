"""Factory Memory Portal — Streamlit App Entrypoint.

Enforces the portal storage guard, demo-grade login, and role-based `st.navigation`.
Run with: `streamlit run project/ui/app.py`
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, List

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.portal.auth import AuthError, Principal, login, refresh_principal, seed_admin_from_env  # noqa: E402
from project.portal.db import SCHEMA_VERSION, ensure_schema, get_portal_db  # noqa: E402
from project.portal.rbac import has_permission  # noqa: E402
from project.portal.storage import (  # noqa: E402
    StorageGuardError,
    get_portal_storage_root,
    validate_portal_knowledge_store,
)
from project.ui import theme  # noqa: E402

UI_DIR = Path(__file__).resolve().parent


def pages_for_principal(principal: Principal) -> List[Any]:
    """Return the `st.Page` list permitted for `principal`'s role."""
    pages: List[Any] = []
    if has_permission(principal, "chat:ask"):
        pages.append(
            st.Page(str(UI_DIR / "pages" / "0_Worker_Dashboard.py"), title="Worker Dashboard", icon="🏠", default=True)
        )
        pages.append(st.Page(str(UI_DIR / "chat_page.py"), title="Chat", icon="💬"))
    if has_permission(principal, "chat:ask") and has_permission(principal, "knowledge:view"):
        pages.append(st.Page(str(UI_DIR / "pages" / "8_Knowledge_Search.py"), title="Knowledge Search", icon="📚"))
    if has_permission(principal, "issue:report"):
        pages.append(st.Page(str(UI_DIR / "pages" / "10_My_Reports.py"), title="My Reports", icon="🚩"))
    if has_permission(principal, "submission:create"):
        pages.append(st.Page(str(UI_DIR / "pages" / "13_Submit_Knowledge.py"), title="Submit Knowledge", icon="🛠️"))
    if has_permission(principal, "submission:view_own"):
        pages.append(st.Page(str(UI_DIR / "pages" / "14_My_Submissions.py"), title="My Submissions", icon="📬"))
    if has_permission(principal, "review:view"):
        pages.append(
            st.Page(
                str(UI_DIR / "pages" / "15_Reviewer_Dashboard.py"),
                title="Reviewer Dashboard",
                icon="🧭",
                default=not pages,
            )
        )
        pages.append(st.Page(str(UI_DIR / "pages" / "1_Review_Queue.py"), title="Review Queue", icon="📝"))
    if has_permission(principal, "review:view"):
        pages.append(st.Page(str(UI_DIR / "pages" / "12_Review_History.py"), title="Review History", icon="🗂️"))
    if has_permission(principal, "review:view") and has_permission(principal, "knowledge:view"):
        pages.append(st.Page(str(UI_DIR / "pages" / "9_Approved_Knowledge.py"), title="Approved Knowledge", icon="✅"))
    if has_permission(principal, "issue:triage"):
        pages.append(
            st.Page(str(UI_DIR / "pages" / "11_Issues_Escalations.py"), title="Issues & Escalations", icon="🚨")
        )
    if has_permission(principal, "admin:dashboard"):
        pages.append(
            st.Page(
                str(UI_DIR / "pages" / "3_Admin_Dashboard.py"),
                title="Admin Dashboard",
                icon="📊",
                default=not pages,
            )
        )
    if has_permission(principal, "admin:users"):
        pages.append(
            st.Page(
                str(UI_DIR / "pages" / "4_Users_Roles.py"),
                title="Users & Roles",
                icon="👥",
            )
        )
    if has_permission(principal, "admin:monitor"):
        pages.append(
            st.Page(
                str(UI_DIR / "pages" / "5_Agent_Safety_Monitor.py"),
                title="Agent & Safety Monitor",
                icon="🛡️",
            )
        )
    if has_permission(principal, "admin:audit"):
        pages.append(
            st.Page(
                str(UI_DIR / "pages" / "6_Audit_Log.py"),
                title="Audit Log",
                icon="📜",
            )
        )
    if has_permission(principal, "admin:settings"):
        pages.append(
            st.Page(
                str(UI_DIR / "pages" / "7_Settings.py"),
                title="Settings",
                icon="⚙️",
            )
        )
    if has_permission(principal, "admin:trace_viewer"):
        pages.append(
            st.Page(
                str(UI_DIR / "pages" / "2_Trace_Viewer.py"),
                title="Trace Viewer",
                icon="🔍",
                default=not pages,
            )
        )
    if has_permission(principal, "knowledge:view"):
        pages.append(
            st.Page(
                str(UI_DIR / "pages" / "12_Roadmap.py"),
                title="Roadmap",
                icon="🗺️",
            )
        )
    return pages


def _signed_out_page() -> None:
    """Placeholder page used before sign-in; the login form is rendered by main()."""


def _hide_page_list() -> None:
    """Register one hidden page so Streamlit does not auto-list `project/ui/pages/` in the sidebar.

    Without a `st.navigation` call in the run (sign-in screen, storage error), Streamlit falls
    back to listing every file in `pages/`. The pages still refuse access, but the list leaks
    the page names, so every early exit calls this first.
    """
    st.navigation([st.Page(_signed_out_page, title="Sign in", default=True)], position="hidden")


def main() -> None:
    st.set_page_config(page_title="Factory Memory", page_icon="🏭", layout="wide")

    try:
        storage_root = get_portal_storage_root()
        # Chat, Knowledge Search and the review pages all read the KnowledgeStore named by
        # FACTORY_MEMORY_STORAGE, and every read writes an audit row there: refuse the
        # benchmark store and the repo default before anything opens it.
        validate_portal_knowledge_store(portal_root=storage_root)
    except StorageGuardError as exc:
        _hide_page_list()
        st.error(f"{exc} Run python scripts/setup_portal_demo.py first (see the README Portal section).")
        st.stop()
        return

    conn = get_portal_db(storage_root=storage_root)
    try:
        ensure_schema(conn)
        seed_admin_from_env(conn)

        principal: Principal | None = st.session_state.get("principal")
        if principal is not None:
            # Re-read the account every run: a deactivation or role change applies at once,
            # not only at the next sign-in.
            current = refresh_principal(conn, principal)
            if current is None:
                st.session_state.pop("principal", None)
                st.session_state["portal_signed_out_reason"] = "Your account is no longer active. Sign in again."
            elif current != principal:
                st.session_state["principal"] = current
            principal = current
        if principal is None:
            _hide_page_list()
            theme.inject_css()
            reason = st.session_state.pop("portal_signed_out_reason", None)
            _, center, _ = st.columns([1, 1.4, 1])
            with center:
                if reason:
                    st.warning(reason)
                theme.section_header("LOCAL DEMO // AUTHENTICATION")
                st.title("🏭 Factory Memory Portal")
                st.caption(
                    "Demo-grade authentication (scrypt-hashed passwords, three fixed roles, one role per account)."
                )
                with st.form("portal_login"):
                    username = st.text_input("Username")
                    password = st.text_input("Password", type="password")
                    submitted = st.form_submit_button("Sign in", use_container_width=True)
                if submitted:
                    try:
                        principal = login(conn, username, password)
                        st.session_state["principal"] = principal
                        st.rerun()
                    except AuthError as exc:
                        st.error(str(exc))
            st.stop()
            return
    finally:
        conn.close()

    theme.inject_css(principal.role)
    theme.status_strip(
        username=principal.username,
        role=principal.role,
        schema_version=SCHEMA_VERSION,
    )

    with st.sidebar:
        st.markdown(theme.chip(principal.role, principal.role.lower()), unsafe_allow_html=True)
        st.text(f"Signed in as {principal.username} ({principal.role})")
        if st.button("Sign out", key="portal_sign_out", use_container_width=True):
            st.session_state.pop("principal", None)
            st.rerun()

    pages = pages_for_principal(principal)
    if not pages:
        st.error("No pages are available for your role.")
        st.stop()
        return

    st.navigation({f"{principal.role.upper()} WORKSPACE": pages}).run()


def _running_in_streamlit() -> bool:
    if __name__ == "__main__":
        return True
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        return get_script_run_ctx() is not None
    except Exception:
        return False


if _running_in_streamlit():
    main()
