"""Worker Dashboard page (default landing page for Worker role)."""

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
from project.portal.services import dashboard  # noqa: E402

try:
    st.set_page_config(page_title="Worker Dashboard", page_icon="🏠", layout="wide")
except Exception:
    pass


STATUS_LABELS = {
    "extracting": "Extracting", "extraction_failed": "Extraction failed", "pending": "Pending review",
    "under_review": "Under review", "approved": "Approved", "rejected": "Rejected", "resubmitted": "Resubmitted",
}


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "chat:ask")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    st.title("🏠 Worker Dashboard")
    conn = get_portal_db()
    try:
        ensure_schema(conn)
        data = dashboard.worker_dashboard(conn, principal)
    finally:
        conn.close()

    st.subheader("Quick Actions")
    ui_dir = Path(__file__).resolve().parents[1]
    for label, page in data["quick_actions"]:
        try:
            st.page_link(str(ui_dir / page), label=label)
        except Exception:  # Page not registered in this run (e.g. opened on its own in a test).
            st.text(f"• {label}")

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Submission Status Counts")
        sub = data["submissions"]
        if sub["status"] == "ok":
            st.metric("Total Submissions", sub["total"])
            if sub.get("unseen"):
                st.success(f"{sub['unseen']} new reviewer decision(s): see My Submissions.")
            for k, v in sorted(sub["counts"].items()):
                st.text(f"{STATUS_LABELS.get(k, k)}: {v}")
        else:
            st.info(sub["message"])

    with c2:
        st.subheader("Open Issue Reports")
        rep = data["reports"]
        if rep["status"] == "ok":
            st.metric("Open Reports", rep["open_count"])
            for r in rep["open_reports"]:
                st.text(f"[{r.get('trace_id')}] ({r.get('kind')}) {r.get('text')}")
        else:
            st.info(rep["message"])

    st.divider()
    st.subheader("Recent Chats")
    if not data["recent_chats"]:
        st.text("No recent chats yet.")
    else:
        for item in data["recent_chats"]:
            m_label = item.get("asset_id") or item.get("machine_id") or "auto"
            st.text(f"[{item['trace_id']}] ({m_label}) {item['query']}")


main()
