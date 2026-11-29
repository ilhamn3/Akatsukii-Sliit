"""Worker Dashboard page (default landing page for Worker role)."""

from __future__ import annotations

from collections import Counter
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
from project.ui import theme  # noqa: E402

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

    theme.section_header("WORKER PORTAL // OVERVIEW")
    st.title("🏠 Worker Dashboard")
    conn = get_portal_db()
    try:
        ensure_schema(conn)
        data = dashboard.worker_dashboard(conn, principal)
    finally:
        conn.close()

    sub = data["submissions"]
    rep = data["reports"]

    if sub["status"] == "ok":
        counts = sub["counts"]
        pending_cnt = counts.get("pending", 0) + counts.get("under_review", 0)
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            theme.card("Total Submissions", sub["total"], "Pipeline A", accent="worker")
        with k2:
            theme.card("Pending / Review", pending_cnt, "Awaiting decision", accent="info")
        with k3:
            theme.card("Approved", counts.get("approved", 0), "In portal store", accent="success")
        with k4:
            theme.card("Rejected", counts.get("rejected", 0), "Needs resubmission", accent="danger" if counts.get("rejected", 0) else "neutral")
        if sub.get("unseen"):
            st.success(f"{sub['unseen']} new reviewer decision(s): see My Submissions.")
    else:
        st.info(sub["message"])

    theme.section_header("QUICK ACTIONS")
    ui_dir = Path(__file__).resolve().parents[1]
    q_cols = st.columns(max(1, len(data["quick_actions"])))
    for col, (label, page) in zip(q_cols, data["quick_actions"]):
        with col:
            try:
                st.page_link(str(ui_dir / page), label=label)
            except Exception:
                st.text(f"• {label}")

    c1, c2 = st.columns(2)
    with c1:
        theme.section_header("RECENT DIAGNOSTIC CHATS")
        if not data["recent_chats"]:
            st.text("no data yet")
        else:
            for item in data["recent_chats"]:
                m_label = item.get("asset_id") or item.get("machine_id") or "auto"
                st.text(f"[{item['trace_id']}] ({m_label}) {item['query']}")

    with c2:
        theme.section_header("OPEN ISSUE REPORTS")
        if rep["status"] == "ok":
            theme.card("Open Reports", rep["open_count"], "For human review only", accent="warning" if rep["open_count"] else "neutral")
            if not rep["open_reports"]:
                st.text("no data yet")
            else:
                for r in rep["open_reports"]:
                    st.text(f"[{r.get('trace_id')}] ({r.get('kind')}) {r.get('text')}")
        else:
            st.info(rep["message"])

    theme.section_header("CHAT ACTIVITY BY DAY")
    day_counts = Counter(str(item.get("created_at") or "")[:10] for item in data["recent_chats"] if item.get("created_at"))
    if day_counts:
        st.bar_chart({"chats": dict(sorted(day_counts.items()))})
    else:
        st.text("no data yet")


main()
