"""My Reports (Worker): report an answer as incorrect or unsafe, and follow what happened to it.

This is the Reports part of the planned "My Submissions & Reports" page; it can become a tab there.
"""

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
from project.portal.services import chat_log, issues  # noqa: E402

try:
    st.set_page_config(page_title="My Reports", page_icon="🚩", layout="wide")
except Exception:
    pass

KIND_LABELS = {"unsafe": "Unsafe instruction", "incorrect": "Incorrect answer"}
STATUS_LABELS = {"open": "Open, waiting for a reviewer", "resolved": "Resolved", "dismissed": "Dismissed"}


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "issue:report")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    st.title("🚩 My Reports")
    st.caption("Reports are reviewed by a Reviewer. They are stored for review only and never change "
               "what the assistant retrieves.")

    conn = get_portal_db()
    try:
        ensure_schema(conn)
        recent = chat_log.list_for_user(conn, principal, limit=20)
        st.subheader("Report an answer")
        if not recent:
            st.info("Ask a question in Chat first; you can report any answer you received.")
        else:
            labels = {r["trace_id"]: f"[{r['trace_id']}] {r['query'][:80]}" for r in recent}
            with st.form("report_form", clear_on_submit=True):
                trace_id = st.selectbox("Answer", list(labels), format_func=lambda t: labels[t])
                kind = st.radio("Problem", list(KIND_LABELS), format_func=lambda k: KIND_LABELS[k],
                                horizontal=True)
                text = st.text_area("What is wrong?", placeholder="e.g. it skipped the lockout step")
                sent = st.form_submit_button("Send report")
            if sent:
                try:
                    issues.report_issue(conn, principal, trace_id, kind, text)
                    st.success("Report sent for review.")
                except ValueError as exc:
                    st.error(str(exc))

        st.subheader("My reports")
        mine = issues.my_reports(conn, principal)
    finally:
        conn.close()

    if not mine:
        st.info("You have not reported any answers yet.")
        return
    for r in mine:
        with st.container(border=True):
            st.text(f"#{r['id']} | {KIND_LABELS[r['kind']]} | {STATUS_LABELS[r['status']]} | trace {r['trace_id']}")
            st.text(f"Reported: {r['created_at']}")
            st.text("Your report: " + r["text"])
            if r["status"] != "open":
                st.text(f"Reviewer's reason: {r['resolution_reason']} ({r['resolved_at']})")


main()
