"""Factory Memory — Chat Troubleshooting Page (Portal Worker view)."""

from __future__ import annotations

import html
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv

    _env_file = ROOT / ".env"
    if _env_file.exists():
        load_dotenv(dotenv_path=_env_file)
except ImportError:
    pass

from project.core import api as core_api  # noqa: E402
from project.portal.auth import Principal  # noqa: E402
from project.portal.db import ensure_schema, get_portal_db  # noqa: E402
from project.portal.rbac import AuthorizationError, require  # noqa: E402
from project.portal.services import chat_log, feedback, issues, knowledge  # noqa: E402
from project.ui import theme  # noqa: E402

try:
    st.set_page_config(page_title="Factory Memory — Chat", page_icon="🏭", layout="wide")
except Exception:
    pass

MACHINE_OPTIONS = [
    "Auto-detect",
    "cnc_lathe",
    "hydraulic_press",
    "injection_moulding",
    "conveyor_line",
    "air_compressor",
]

_OUTCOME_LABELS = {
    "worked": "Worked",
    "partly_worked": "Partly worked",
    "failed": "Failed",
}


def _provenance_badge(verified_by: Optional[str]) -> str:
    """Same rule as Knowledge Search; `run_query` reports 'unknown' when a record carries no name."""
    vb = str(verified_by or "").strip()
    if not vb or vb.lower() == "unknown":
        return "provenance unknown"
    return knowledge.provenance_badge(vb)["badge"]


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


@st.cache_resource(show_spinner=False)
def _warm_store_and_graph() -> bool:
    """Ensure Pipeline B graph/store/embedder are cached once per Streamlit process."""
    try:
        core_api._get_cached_graph("B")
        return True
    except Exception:
        return False


def _render_flag_banners(flags: Dict[str, Any]) -> None:
    if flags.get("fake_llm"):
        st.warning("FAKE LLM ACTIVE: Simulated output only — not a real model response.")
    if flags.get("stub"):
        st.warning("STUB BACKEND ACTIVE: One or more pipeline nodes are running in stub mode.")
    llm_check = str(flags.get("llm_check") or "")
    if llm_check and (llm_check.startswith("skipped") or llm_check == "unavailable"):
        st.warning(f"LLM safety oversight unavailable (`{_esc(llm_check)}`): deterministic rules only.")


def _render_feedback_controls(
    *,
    principal: Principal,
    trace_id: Optional[str],
    machine_type: Optional[str],
    asset_id: Optional[str],
    query_text: str,
    key_prefix: str,
) -> None:
    if not trace_id:
        return

    st.caption("Feedback and reports are stored for review only and never change retrieval.")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("Helpful", key=f"{key_prefix}_helpful"):
            conn = get_portal_db()
            try:
                ensure_schema(conn)
                feedback.submit_feedback(conn, principal, trace_id=trace_id, helpful=True)
                st.success("Marked as helpful.")
            except Exception as exc:
                st.error(str(exc))
            finally:
                conn.close()
    with c2:
        if st.button("Not helpful", key=f"{key_prefix}_not_helpful"):
            conn = get_portal_db()
            try:
                ensure_schema(conn)
                feedback.submit_feedback(conn, principal, trace_id=trace_id, helpful=False)
                st.info("Marked as not helpful.")
            except Exception as exc:
                st.error(str(exc))
            finally:
                conn.close()
    with st.expander("Report this answer"):
        # The report text is the Worker's own explanation (not the question): reviewers already get
        # the question and answer as a snapshot from the chat log.
        kind = st.radio("Problem", ["incorrect", "unsafe"], key=f"{key_prefix}_report_kind", horizontal=True,
                        format_func=lambda k: "Incorrect answer" if k == "incorrect" else "Unsafe instruction")
        why = st.text_area("What is wrong?", key=f"{key_prefix}_report_text")
        if st.button("Send report", key=f"{key_prefix}_report", disabled=not why.strip()):
            conn = get_portal_db()
            try:
                ensure_schema(conn)
                issues.report_issue(conn, principal, trace_id, kind, why)
                st.success("Reported for review. Follow it in My Reports.")
            except Exception as exc:
                st.error(str(exc))
            finally:
                conn.close()

    outcome_choice = st.selectbox(
        "Repair outcome",
        options=list(_OUTCOME_LABELS.keys()),
        format_func=lambda k: _OUTCOME_LABELS[k],
        key=f"{key_prefix}_outcome_select",
    )
    if st.button("Save outcome", key=f"{key_prefix}_save_outcome"):
        conn = get_portal_db()
        try:
            ensure_schema(conn)
            feedback.submit_feedback(conn, principal, trace_id=trace_id, repair_outcome=outcome_choice)
            st.success(f"Saved outcome: {_OUTCOME_LABELS[outcome_choice]}")
        except Exception as exc:
            st.error(str(exc))
        finally:
            conn.close()

    if outcome_choice == "failed":
        if st.button("Draft submission from failed outcome", key=f"{key_prefix}_prefill"):
            st.session_state["prefill_submission"] = {
                "machine_type": machine_type,
                "asset_id": asset_id,
                "query": query_text,
                "trace_id": trace_id,
            }
            st.info("Draft pre-filled for your next submission (not queued automatically).")


def show_answer(result: Dict[str, Any], elapsed_s: Optional[float] = None) -> None:
    """Render a `project.core.api.run_query` result dict."""
    flags = result.get("flags") or {}
    _render_flag_banners(flags)

    if elapsed_s is not None:
        st.caption(f"Trace ID: `{_esc(result.get('trace_id'))}` · Elapsed: `{elapsed_s:.1f} s`")
    elif result.get("trace_id"):
        st.caption(f"Trace ID: `{_esc(result.get('trace_id'))}`")

    # 1. API / Pipeline Error Panel
    err = result.get("error")
    if err:
        st.error(f"Pipeline Error ({err.get('type', 'Error')}): {err.get('message', 'Unknown error')}")
        return

    # 2. Clarification Request
    if result.get("clarification_needed"):
        st.info(f"Clarification needed: {result.get('clarification_question')}")
        return

    final_ans = result.get("final_answer") or {}
    refusal = result.get("refusal") or final_ans.get("refusal")
    abstained = bool(final_ans.get("abstained"))
    escalated = bool(final_ans.get("escalated"))
    ticket_id = result.get("escalation_ticket_id") or final_ans.get("escalation_ticket_id")

    # 3. Safety Refusal
    if refusal:
        st.error(f"Safety Refusal: {refusal}")

    # 4. Abstained / Escalated status
    if abstained or escalated:
        status_label = "Abstained / Escalated" if (abstained and escalated) else ("Abstained" if abstained else "Escalated")
        reason = final_ans.get("abstention_reason") or "Safety or evidence verification requires supervisor review."
        ticket_part = f" · Ticket ID: `{_esc(ticket_id)}`" if ticket_id else ""
        st.warning(f"{status_label}: {reason}{ticket_part}")

    # 5. Safety Notes FIRST (above diagnosis and steps)
    warnings = final_ans.get("safety_warnings") or []
    if warnings:
        st.markdown('<div class="fm-safety-box">', unsafe_allow_html=True)
        st.markdown("**Safety Notes:**")
        for w in warnings:
            st.info(str(w))
        st.markdown("</div>", unsafe_allow_html=True)

    # 6. Diagnosis & Recommended Steps
    if final_ans.get("diagnosed_cause"):
        st.markdown(f"**Diagnosed Cause:** {_esc(final_ans['diagnosed_cause'])}")

    steps: List[Dict[str, Any]] = final_ans.get("steps") or []
    if steps:
        st.markdown("**Recommended Steps:**")
        for s in steps:
            num = s.get("step_number", "")
            inst = _esc(s.get("instruction", ""))
            cits = s.get("evidence_ids") or []
            cit_str = " " + " ".join(f"`{_esc(c)}`" for c in cits) if cits else ""
            st.markdown(f"{num}. {inst}{cit_str}")

    # FinalAnswer names this field `alternative_hypotheses` (project/core/schemas.py).
    hypotheses = final_ans.get("alternative_hypotheses") or final_ans.get("hypotheses") or []
    if hypotheses:
        st.markdown("**Diagnostic Hypotheses** *(confidence: model-estimated, uncalibrated)*:")
        for hyp in hypotheses:
            fault = _esc(hyp.get("fault", "unknown"))
            conf = hyp.get("confidence", 0.0)
            st.markdown(f"- {fault} (model-estimated, uncalibrated confidence: `{conf:.2f}`)")

    # 7. Failed Attempts to Avoid
    failed = final_ans.get("failed_attempts_to_avoid") or []
    if failed:
        st.markdown("**Failed Attempts to Avoid:**")
        for item in failed:
            st.warning(f"Avoid: {item}")

    # 8. Evidence Panel (with provenance badge & similarity label)
    evidence: List[Dict[str, Any]] = result.get("evidence") or []
    if evidence:
        st.markdown("**Cited Source Episodes (Evidence Panel):**")
        for ev in evidence:
            eid = _esc(ev.get("evidence_id") or "EV")
            ep_id = _esc(ev.get("episode_id") or "unknown")
            sim = ev.get("similarity_score", 0.0)
            badge = _provenance_badge(ev.get("verified_by"))
            with st.expander(f"📄 {eid} · Episode `{ep_id}` (similarity: {sim:.3f}) · [{badge}]"):
                st.text(f"Provenance badge: {badge}")
                st.text(f"verified_by: {ev.get('verified_by', 'unknown')}")
                st.text(f"Outcome: {ev.get('outcome', 'unknown')}")
                st.text(f"Snippet: {ev.get('snippet', '')}")


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "chat:ask")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    _warm_store_and_graph()

    theme.section_header("WORKER PORTAL // PIPELINE B ASSISTANT")
    st.title("🏭 Factory Memory — Shop-Floor Assistant")
    st.caption("Grounded troubleshooting backed by Pipeline B (`project.core.api.run_query`).")

    with st.sidebar:
        selected_machine = st.selectbox("Machine Type (optional)", MACHINE_OPTIONS, index=0)
        asset_id = st.text_input("Asset ID (optional)", value="", placeholder="e.g. CNC-02").strip()
        st.caption(
            "Benchmarked results cover machine-type queries only; asset-scoped answers were not benchmarked."
        )
        st.divider()
        st.subheader("Recent Chats")
        try:
            conn = get_portal_db()
            try:
                ensure_schema(conn)
                recent = chat_log.list_for_user(conn, principal, limit=10)
            finally:
                conn.close()
            if not recent:
                st.text("No recent chats yet.")
            else:
                for item in recent:
                    m_label = item.get("asset_id") or item.get("machine_id") or "auto"
                    st.text(f"[{item['trace_id']}] ({m_label}) {item['query']}")
        except Exception as exc:
            st.error(f"Could not load recent chats: {exc}")

    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "last_trace_id" not in st.session_state:
        st.session_state.last_trace_id = None
    if "last_trace_events" not in st.session_state:
        st.session_state.last_trace_events = []

    for idx, m in enumerate(st.session_state.messages):
        with st.chat_message(m["role"]):
            if m["role"] == "user":
                st.text(m["text"])
            else:
                show_answer(m["result"], elapsed_s=m.get("elapsed_s"))
                if not m["result"].get("error"):
                    _render_feedback_controls(
                        principal=principal,
                        trace_id=m["result"].get("trace_id"),
                        machine_type=m.get("machine_type"),
                        asset_id=m.get("asset_id"),
                        query_text=m.get("query_text", ""),
                        key_prefix=f"fb_{idx}_{m['result'].get('trace_id') or idx}",
                    )

    query = st.chat_input("Describe the machine problem...")
    if query:
        st.session_state.messages.append({"role": "user", "text": query})
        machine_arg = None if selected_machine == "Auto-detect" else selected_machine
        asset_arg = asset_id or None
        with st.spinner("Running Pipeline B (Diagnostic -> Retrieval -> Orchestrator -> Safety; ~15–30 s)..."):
            t0 = time.perf_counter()
            result = core_api.run_query(
                query=query,
                machine_type=machine_arg,
                machine_id=asset_arg,
                worker_id=principal.username,
            )
            elapsed_s = time.perf_counter() - t0

        trace_id = result.get("trace_id")
        if trace_id and not result.get("error"):
            conn = get_portal_db()
            try:
                ensure_schema(conn)
                chat_log.log_chat(
                    conn,
                    principal,
                    trace_id=trace_id,
                    query=query,
                    machine_id=machine_arg,
                    asset_id=asset_arg,
                    result=result,
                )
            finally:
                conn.close()

        st.session_state.last_trace_id = trace_id
        st.session_state.last_trace_events = result.get("trace_events") or []
        st.session_state.messages.append({
            "role": "assistant",
            "result": result,
            "elapsed_s": elapsed_s,
            "machine_type": machine_arg,
            "asset_id": asset_arg,
            "query_text": query,
        })
        st.rerun()


main()
