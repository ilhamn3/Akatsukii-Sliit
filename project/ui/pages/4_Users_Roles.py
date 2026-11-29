"""Admin Users & Roles management page."""

from __future__ import annotations

import importlib
from pathlib import Path
import sys
from typing import Optional

import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.portal.auth import VALID_ROLES, Principal  # noqa: E402
from project.portal.db import ensure_schema, get_portal_db  # noqa: E402
from project.portal.rbac import AuthorizationError, require  # noqa: E402
from project.portal.services import users  # noqa: E402

try:
    st.set_page_config(page_title="Users & Roles", page_icon="👥", layout="wide")
except Exception:
    pass


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "admin:users")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    st.title("👥 Users & Roles")

    conn = get_portal_db()
    try:
        ensure_schema(conn)
        user_list = users.list_users(conn, principal)
        st.subheader("Existing Accounts")
        for u in user_list:
            state = "active" if u["is_active"] else "inactive"
            st.text(f"{u['username']} | role={u['role']} | {state} | created={u['created_at']}")

        st.divider()
        st.subheader("Create User")
        with st.form("create_user_form"):
            new_username = st.text_input("Username")
            new_password = st.text_input("Password (min 8 chars)", type="password")
            new_role = st.selectbox("Role", list(VALID_ROLES))
            create_btn = st.form_submit_button("Create User")
        if create_btn:
            try:
                created = users.create_user(
                    conn, principal, username=new_username, password=new_password, role=new_role
                )
                st.success(f"Created {created.username} ({created.role}).")
            except Exception as exc:
                st.error(str(exc))

        st.divider()
        st.subheader("Manage Account")
        usernames = [u["username"] for u in user_list]
        if usernames:
            target_user = st.selectbox("Select user", usernames, key="manage_target_user")
            role_choice = st.selectbox("Assign role", list(VALID_ROLES), key="manage_role_choice")
            c1, c2, c3 = st.columns(3)
            with c1:
                if st.button("Assign Role", key="btn_assign_role"):
                    try:
                        users.assign_role(conn, principal, username=target_user, role=role_choice)
                        st.success(f"Updated role for {target_user} to {role_choice}.")
                    except Exception as exc:
                        st.error(str(exc))
            with c2:
                if st.button("Deactivate", key="btn_deactivate"):
                    try:
                        users.deactivate_user(conn, principal, username=target_user)
                        st.success(f"Deactivated {target_user}.")
                    except Exception as exc:
                        st.error(str(exc))
            with c3:
                if st.button("Activate", key="btn_activate"):
                    try:
                        users.activate_user(conn, principal, username=target_user)
                        st.success(f"Activated {target_user}.")
                    except Exception as exc:
                        st.error(str(exc))

            with st.form("reset_pw_form"):
                reset_pw = st.text_input("New password", type="password")
                reset_btn = st.form_submit_button("Reset Password")
            if reset_btn:
                try:
                    users.reset_password(conn, principal, username=target_user, new_password=reset_pw)
                    st.success(f"Password reset for {target_user}.")
                except Exception as exc:
                    st.error(str(exc))

        st.divider()
        st.subheader("Reviewer Workload")
        try:
            review_mod = importlib.import_module("project.portal.services.review")
            workload_fn = getattr(review_mod, "workload", None)
            if callable(workload_fn):
                st.json(workload_fn(conn))
            else:
                st.info("available after review service lands")
        except ModuleNotFoundError:
            st.info("available after review service lands")
    finally:
        conn.close()


main()
