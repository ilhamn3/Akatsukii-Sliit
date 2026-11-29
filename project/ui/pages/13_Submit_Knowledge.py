"""Submit Knowledge (Worker): report a repair; it goes through Pipeline A to a reviewer.

The form is turned into a text capture, Agent 2 extracts a draft with a source quote for
every fact and Agent 3 validates it into the review queue. Nothing is retrievable until a
reviewer approves it. Pre-fill comes from the Chat page (an answer marked Failed) or from
My Submissions (resubmitting a rejected report); the page never submits on its own.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any, Dict, Optional

import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.portal.auth import Principal  # noqa: E402
from project.portal.db import ensure_schema, get_portal_db  # noqa: E402
from project.portal.rbac import AuthorizationError, require  # noqa: E402
from project.portal.services import submissions  # noqa: E402

try:
    st.set_page_config(page_title="Submit Knowledge", page_icon="🛠️", layout="wide")
except Exception:
    pass

STATUS_TEXT = {
    "pending_review": "waiting for a reviewer",
    "extraction_failed": "extraction failed",
    "extracting": "extracting",
    "approved": "approved",
    "rejected": "rejected",
}


def _initial(conn, principal: Principal) -> Dict[str, Any]:
    """Pre-fill values: a resubmission's old form, or the chat hand-off, else empty."""
    resubmit_id = st.session_state.get("resubmit_from")
    if resubmit_id is not None:
        for sub in submissions.my_submissions(conn, principal):
            if sub["id"] == resubmit_id:
                return {**sub["form"], "_resubmit": resubmit_id, "_feedback": sub["reviewer_feedback"]}
    prefill = st.session_state.get("prefill_submission") or {}
    if prefill:
        return {"machine_type": prefill.get("machine_type"), "machine_id": prefill.get("asset_id"),
                "symptoms": [prefill["query"]] if prefill.get("query") else [],
                "source_trace_id": prefill.get("trace_id")}
    return {}


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "submission:create")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    st.title("🛠️ Submit Knowledge")
    st.caption("Describe a repair you did. A reviewer checks it before the assistant can use it. "
               "Chat answers and feedback never enter the review queue by themselves.")
    if os.getenv("FACTORY_FAKE_LLM") == "1":
        st.warning("FAKE LLM ACTIVE: extraction uses the offline canned response, not a model. "
                   "Reviewers see the draft marked as fixture output.")

    result = st.session_state.pop("submit_result", None)
    if result:
        status = result["status"]
        if status == "extraction_failed":
            st.error(f"Submission {result['id']} was saved, but extraction failed. See My Submissions.")
            st.text(result.get("extraction_error") or "")
        else:
            st.success(f"Submission {result['id']} sent: {STATUS_TEXT.get(status, status)} "
                       f"(queue item {result['queue_item_id']}).")

    conn = get_portal_db()
    try:
        ensure_schema(conn)
        init = _initial(conn, principal)
        if init.get("_resubmit") is not None:
            st.info(f"Resubmitting submission {init['_resubmit']}. Edit it, then send it again.")
            st.text(f"Reviewer feedback: {init.get('_feedback') or '-'}")
            if st.button("Cancel resubmission", key="cancel_resubmit"):
                st.session_state.pop("resubmit_from", None)
                st.rerun()
        elif init.get("source_trace_id"):
            st.info("Pre-filled from a chat answer you marked as failed. Check every field before sending.")
            st.text(f"Chat answer: {init['source_trace_id']}")

        machines = submissions.machine_types()
        current = init.get("machine_type")
        attempts = list(init.get("failed_attempts") or [])
        attempts += [{}] * (2 - len(attempts))
        with st.form("submit_knowledge"):
            c1, c2 = st.columns(2)
            machine = c1.selectbox("Machine type", machines,
                                   index=machines.index(current) if current in machines else 0)
            asset = c2.text_input("Asset / machine ID (optional)", value=init.get("machine_id") or "")
            symptoms = st.text_area("Symptoms, one per line", value="\n".join(init.get("symptoms") or []))
            root_cause = st.text_input("Root cause you found", value=init.get("root_cause") or "")
            steps = st.text_area("Repair steps in order, one per line", value="\n".join(init.get("steps") or []))
            c3, c4 = st.columns(2)
            tools = c3.text_area("Tools used, one per line", value="\n".join(init.get("tools") or []))
            parts = c4.text_area("Parts replaced, one per line", value="\n".join(init.get("parts") or []))
            safety = st.text_area("Safety precautions, one per line",
                                  value="\n".join(init.get("safety_warnings") or []))
            st.markdown("**Fixes that did not work (optional)**")
            failed = []
            for idx, attempt in enumerate(attempts[:2]):
                a1, a2, a3 = st.columns(3)
                failed.append({
                    "action": a1.text_input(f"Tried ({idx + 1})", value=attempt.get("action") or ""),
                    "outcome": a2.text_input(f"Result ({idx + 1})", value=attempt.get("outcome") or ""),
                    "why_failed": a3.text_input(f"Why it failed ({idx + 1})", value=attempt.get("why_failed") or ""),
                })
            outcome = st.text_input("Outcome after the repair", value=init.get("outcome") or "")
            notes = st.text_area("Other notes (free text)", value=init.get("notes") or "")
            st.caption("Attachments (photos, documents) and audio recordings are planned, not built yet.")
            sent = st.form_submit_button("Send for review")

        if sent:
            form = {"machine_type": machine, "asset_id": asset, "symptoms": symptoms, "root_cause": root_cause,
                    "steps": steps, "tools": tools, "parts": parts, "safety_precautions": safety,
                    "failed_attempts": failed, "outcome": outcome, "notes": notes,
                    "source_trace_id": init.get("source_trace_id")}
            try:
                with st.spinner("Extracting and validating your report (Agent 2, Agent 3)..."):
                    if init.get("_resubmit") is not None:
                        out = submissions.resubmit(conn, principal, int(init["_resubmit"]), form)
                    else:
                        out = submissions.submit(conn, principal, form)
            except (ValueError, AuthorizationError) as exc:
                st.error(f"Not sent: {exc}")
                return
            st.session_state.pop("prefill_submission", None)
            st.session_state.pop("resubmit_from", None)
            st.session_state["submit_result"] = out
            st.rerun()
    finally:
        conn.close()


main()
