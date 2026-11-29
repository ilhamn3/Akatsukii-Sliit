"""Admin Agent & Safety Monitor page (real UI trace runs only)."""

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
from project.portal.services import monitoring  # noqa: E402

try:
    st.set_page_config(page_title="Agent & Safety Monitor", page_icon="🛡️", layout="wide")
except Exception:
    pass


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "admin:monitor")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    st.title("🛡️ Agent & Safety Monitor")
    st.caption("Computed from `logs/audit_trace.jsonl` for portal chat runs only (traces in the chat log); "
               "test, evaluation, benchmark and fake-LLM runs are excluded.")

    conn = get_portal_db()
    try:
        ensure_schema(conn)
        ui_ids = monitoring.portal_trace_ids(conn)
    finally:
        conn.close()
    stats = monitoring.get_monitoring_stats(principal, ui_trace_ids=ui_ids)
    if not stats["has_data"]:
        st.info(stats["status_message"])

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Real UI Runs", stats["total_runs"])
    c2.metric("Abstain Rate", f"{stats['abstain_rate']:.1%}")
    c3.metric("Escalate Rate", f"{stats['escalate_rate']:.1%}")
    c4.metric("Veto Rate", f"{stats['veto_rate']:.1%}")

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Degraded Runs", stats["degraded_count"])
    c6.metric("Latency p50 (ms)", f"{stats['latency_p50_ms']:.1f}")
    c7.metric("Latency p95 (ms)", f"{stats['latency_p95_ms']:.1f}")
    c8.metric("Latency max (ms)", f"{stats['latency_max_ms']:.1f}")


main()
