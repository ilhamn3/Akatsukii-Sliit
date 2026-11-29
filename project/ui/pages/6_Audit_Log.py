"""Admin Audit Log page."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Optional

import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.portal.auth import Principal  # noqa: E402
from project.portal.db import ensure_schema, get_portal_db  # noqa: E402
from project.portal.rbac import AuthorizationError, require  # noqa: E402
from project.portal.services import admin_stats  # noqa: E402
from project.ui import theme  # noqa: E402

try:
    st.set_page_config(page_title="Audit Log", page_icon="📜", layout="wide")
except Exception:
    pass


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "admin:audit")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    theme.section_header("ADMIN CONSOLE // PORTAL AUDIT LOG")
    st.title("📜 Portal Audit Log")
    c1, c2, c3 = st.columns(3)
    action_filter = c1.text_input("Filter by action", key="audit_action_filter")
    user_filter = c2.text_input("Filter by username", key="audit_user_filter")
    date_filter = c3.text_input("Filter by date prefix (YYYY-MM-DD)", key="audit_date_filter")

    conn = get_portal_db()
    try:
        ensure_schema(conn)
        rows = admin_stats.list_audit_log(
            conn,
            principal,
            action=action_filter,
            username=user_filter,
            date_prefix=date_filter,
        )
    finally:
        conn.close()

    if not rows:
        st.info("No matching audit entries.")
    else:
        for row in rows:
            st.text(
                f"[{row['created_at']}] {row['username']} ({row['role']}) | "
                f"{row['action']} | {row['target']} | {row['details_json'] or ''}"
            )


main()
