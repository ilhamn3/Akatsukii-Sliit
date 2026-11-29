"""Admin Dashboard page (read-only metrics and consistency check)."""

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
from project.portal.services import admin_stats, monitoring  # noqa: E402

try:
    st.set_page_config(page_title="Admin Dashboard", page_icon="📊", layout="wide")
except Exception:
    pass


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "admin:dashboard")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    st.title("📊 Admin Dashboard")
    conn = get_portal_db()
    try:
        ensure_schema(conn)
        data = admin_stats.get_admin_dashboard(conn, principal)
        ui_ids = monitoring.portal_trace_ids(conn)
    finally:
        conn.close()

    c1, c2, c3, c4 = st.columns(4)
    u = data["users_by_role"]
    with c1:
        st.metric("Users (Total)", u["total"])
        st.text(f"Worker: {u['Worker']} | Reviewer: {u['Reviewer']} | Admin: {u['Admin']}")
    with c2:
        m = data["machines"]
        if m["status"] == "ok":
            st.metric("Machine Types", len(m["machine_types"]))
            st.text(f"Distinct assets: {len(m['assets'])}")
        else:
            st.metric("Machines", "unavailable")
            st.text(f"Status: {m['status']}")
    with c3:
        k = data["knowledge"]
        if k["status"] == "ok":
            st.metric("Knowledge Episodes", k["total"])
            st.text(f"Seeded: {k['seeded']} | Reviewer-approved: {k['reviewer_approved']}")
        else:
            st.metric("Knowledge", "unavailable")
            st.text(f"Status: {k['status']}")
    with c4:
        p = data["pending_reviews"]
        if p["status"] == "ok":
            st.metric("Pending Reviews", p["pending_count"])
        else:
            st.metric("Pending Reviews", "unavailable")
            st.text(f"Status: {p['status']}")

    st.divider()
    st.subheader("Agent & Safety Headlines")
    st.caption("Portal chat runs only (traces in the chat log); fake-LLM, test, evaluation and benchmark runs "
               "are excluded. Details on the Agent & Safety Monitor page.")
    try:
        stats = monitoring.get_monitoring_stats(principal, ui_trace_ids=ui_ids)
        h = st.columns(5)
        h[0].metric("Real chat runs", stats["total_runs"])
        h[1].metric("Safety veto / refusal", stats["vetoed_count"])
        h[2].metric("Escalated", stats["escalated_count"])
        h[3].metric("Abstained", stats["abstained_count"])
        h[4].metric("Latency p50 (ms)", f"{stats['latency_p50_ms']:.0f}")
        if not stats["has_data"]:
            st.text(stats["status_message"])
    except Exception as exc:
        st.text(f"Agent statistics unavailable: {exc}")

    st.divider()
    st.subheader("Store & Queue Consistency Check (Read-Only)")
    if st.button("Run Consistency Check", key="run_consistency_check"):
        try:
            report = admin_stats.run_consistency_check(principal)
            if report["ok"]:
                st.success(
                    f"Consistent ({report['total_store_episodes']} store episodes, "
                    f"{report['total_queue_items']} queue items)."
                )
            else:
                st.warning("Inconsistencies detected.")
                st.json(report)
        except Exception as exc:
            st.error(f"Consistency check unavailable: {exc}")

    st.divider()
    st.subheader("Recent Portal Activity")
    if not data["recent_audit"]:
        st.text("No portal activity recorded yet.")
    else:
        for row in data["recent_audit"]:
            st.text(f"[{row['created_at']}] {row['username']} ({row['role']}) -> {row['action']} {row['target']}")


main()
