"""Trace Viewer page (WP6, reading real audit traces via project.core.trace)."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List

import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.core.trace import DEFAULT_LOG_PATH, read_trace  # noqa: E402
from project.portal.auth import Principal  # noqa: E402
from project.portal.rbac import AuthorizationError, require  # noqa: E402
from project.portal.db import ensure_schema, get_portal_db  # noqa: E402
from project.portal.services.monitoring import (  # noqa: E402
    is_fake_or_stub_event,
    is_test_or_eval_event,
    portal_trace_ids,
)

try:
    st.set_page_config(page_title="Trace Viewer", page_icon="🔍", layout="wide")
except Exception:
    pass

_principal: Principal | None = st.session_state.get("principal")
try:
    require(_principal, "admin:trace_viewer")
except AuthorizationError as exc:
    st.error(str(exc))
    st.stop()

def _input(ev: Dict[str, Any]) -> Any:
    return ev.get("input_digest", ev.get("input_data"))


def _output(ev: Dict[str, Any]) -> Any:
    return ev.get("output_digest", ev.get("output_data"))


st.title("🔍 Audit Trace Viewer")
st.caption("Inspect ordered agent handoffs from `logs/audit_trace.jsonl`.")

all_events: List[Dict[str, Any]] = read_trace(str(DEFAULT_LOG_PATH))
session_events: List[Dict[str, Any]] = st.session_state.get("last_trace_events") or []
if session_events:
    seen_keys = {(e.get("trace_id"), e.get("ts"), e.get("agent"), e.get("event")) for e in all_events}
    for e in session_events:
        k = (e.get("trace_id"), e.get("ts"), e.get("agent"), e.get("event"))
        if k not in seen_keys:
            all_events.append(e)

c1, c2 = st.columns(2)
real_filter = c1.selectbox("LLM mode", ["All", "Real only", "Fake / Stub only"], index=0)
source_filter = c2.selectbox("Run source", ["All", "UI runs only", "Other runs (tests, evaluation, benchmark)"], index=0)

# "UI runs" = traces the portal logged in chat_log (Pipeline B IDs carry no source prefix), plus
# the portal's own Pipeline A and review traces (TR-PORTAL-...).
_conn = get_portal_db()
try:
    ensure_schema(_conn)
    ui_trace_ids = portal_trace_ids(_conn)
finally:
    _conn.close()


def _is_ui_run(ev: Dict[str, Any]) -> bool:
    tid = str(ev.get("trace_id") or "")
    return tid in ui_trace_ids or tid.startswith("TR-PORTAL-")


filtered_events: List[Dict[str, Any]] = []
for e in all_events:
    is_fake = is_fake_or_stub_event(e)
    is_test = is_test_or_eval_event(e) or not _is_ui_run(e)
    if real_filter == "Real only" and is_fake:
        continue
    if real_filter == "Fake / Stub only" and not is_fake:
        continue
    if source_filter == "UI runs only" and is_test:
        continue
    if source_filter.startswith("Other runs") and not is_test:
        continue
    filtered_events.append(e)
all_events = filtered_events

# Recent trace IDs (most recent first)
recent_trace_ids: List[str] = []
for ev in reversed(all_events):
    tid = ev.get("trace_id")
    if tid and tid not in recent_trace_ids:
        recent_trace_ids.append(tid)

last_tid = st.session_state.get("last_trace_id")
if last_tid and last_tid not in recent_trace_ids:
    recent_trace_ids.insert(0, last_tid)

if not recent_trace_ids:
    st.info("No audit trace events found yet. Run a query on the Chat page first.")
else:
    default_idx = recent_trace_ids.index(last_tid) if last_tid in recent_trace_ids else 0
    selected_tid = st.selectbox("Select Trace ID (defaults to last query)", recent_trace_ids, index=default_idx)

    events = [e for e in all_events if e.get("trace_id") == selected_tid]
    st.write(f"**Trace `{selected_tid}` — {len(events)} handoff events**")

    if events:
        table_rows = [
            {
                "#": idx,
                "agent": e.get("agent", ""),
                "event": e.get("event", ""),
                "decision": e.get("decision") or "-",
                "latency_ms": e.get("latency_ms"),
                "stub": bool(e.get("stub", False)),
                "error": e.get("error") or (_output(e).get("error") if isinstance(_output(e), dict) else None) or "-",
                "ts": e.get("ts", ""),
            }
            for idx, e in enumerate(events, start=1)
        ]
        st.dataframe(table_rows, use_container_width=True)

        st.markdown("**Handoff Details (in order):**")
        for idx, e in enumerate(events, start=1):
            label = f"{idx}. {e.get('agent', 'Unknown')} — {e.get('event', '')} ({e.get('decision') or '-'})"
            with st.expander(label):
                st.write(f"**Timestamp:** `{e.get('ts', '')}` · **LLM:** `{e.get('llm')}` · **Tokens:** `{e.get('tokens')}` · **Stub:** `{bool(e.get('stub', False))}`")
                if e.get("error"):
                    st.error(f"Error: {e.get('error')}")
                # TraceLogger writes digests (`input_digest` / `output_digest`): truncated summaries.
                if _input(e) is not None:
                    st.markdown("**Input (digest):**")
                    st.json(_input(e))
                if _output(e) is not None:
                    st.markdown("**Output (digest):**")
                    st.json(_output(e))
