"""Issues & Escalations (Reviewer): Worker issue reports and A8 escalation tickets.

Unsafe-instruction reports come first. Resolving or dismissing always needs a reason. Escalation
tickets are read from logs/escalations.jsonl (never written); a ticket occurrence is identified by
ticket ID + trace ID + timestamp because ticket IDs repeat.
"""

from __future__ import annotations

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
from project.portal.services import issues  # noqa: E402

try:
    st.set_page_config(page_title="Issues & Escalations", page_icon="🚨", layout="wide")
except Exception:
    pass

STATUS_FILTER = {"Open": "open", "Resolved": "resolved", "Dismissed": "dismissed", "All": None}


def _snapshot(snap: Dict[str, Any]) -> None:
    fa = snap.get("final_answer") or {}
    st.text(f"Question: {snap.get('query') or ''} ({snap.get('machine_id') or 'no machine'})")
    if snap.get("refusal"):
        st.text("Answer was a refusal: " + str(snap["refusal"]))
    if fa.get("abstained"):
        st.text("Answer abstained: " + str(fa.get("abstention_reason") or ""))
    st.text("Diagnosis given: " + str(fa.get("diagnosed_cause") or "none"))
    steps = fa.get("steps") or []
    if steps:
        st.text("Steps given:\n" + "\n".join(f"{s.get('step_number', i)}. {s.get('instruction', '')}"
                                             for i, s in enumerate(steps, 1)))
    warns = fa.get("safety_warnings") or []
    st.text("Safety warnings given:\n" + ("\n".join(f"- {w}" for w in warns) if warns else "- none"))
    ev = snap.get("evidence") or []
    if ev:
        st.text("Evidence cited: " + ", ".join(str(e.get("episode_id") or e.get("evidence_id")) for e in ev))


def _reports_tab(principal: Principal) -> None:
    choice = st.radio("Show", list(STATUS_FILTER), horizontal=True, key="ie_status")
    conn = get_portal_db()
    try:
        ensure_schema(conn)
        rows = issues.triage_list(conn, principal, status=STATUS_FILTER[choice])
        if not rows:
            st.info("No issue reports here.")
            return
        st.caption("Unsafe-instruction reports are listed first.")
        for r in rows:
            with st.container(border=True):
                if r["kind"] == "unsafe":
                    st.error("Unsafe instruction")
                else:
                    st.warning("Incorrect answer")
                st.text(f"#{r['id']} | trace {r['trace_id']} | by {r['reporter_username']} | {r['created_at']}")
                st.text("Report: " + r["text"])
                with st.expander("Answer the Worker saw"):
                    _snapshot(r["answer_snapshot"])
                if r["status"] != "open":
                    st.text(f"{r['status'].capitalize()}: {r['resolution_reason']} ({r['resolved_at']})")
                    continue
                reason = st.text_input("Reason (required)", key=f"ie_reason_{r['id']}")
                c1, c2 = st.columns(2)
                action = None
                if c1.button("Resolve", key=f"ie_resolve_{r['id']}"):
                    action = issues.resolve
                if c2.button("Dismiss", key=f"ie_dismiss_{r['id']}"):
                    action = issues.dismiss
                if action is not None:
                    try:
                        action(conn, principal, r["id"], reason)
                        st.success("Saved.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
    finally:
        conn.close()


def _escalations_tab(principal: Principal) -> None:
    conn = get_portal_db()
    try:
        ensure_schema(conn)
        tickets = issues.list_escalations(conn, principal)
        if not tickets:
            st.info("No escalation tickets in logs/escalations.jsonl.")
            return
        st.caption("Escalation tickets raised by the safety loop. Open tickets first.")
        for i, t in enumerate(tickets):
            with st.container(border=True):
                st.text(f"{t['ticket_id']} | trace {t['trace_id']} | {t['timestamp']} | status: {t['status']}")
                st.text(f"Question: {t.get('query') or ''} ({t.get('machine') or ''})")
                st.text("Reasons:\n" + "\n".join(f"- {x}" for x in (t.get("reasons") or [])))
                if t.get("rule_ids"):
                    st.text("Rules: " + ", ".join(t["rule_ids"]))
                if t["status"] != "open":
                    st.text(f"Decision by {t['decided_by_username']}: {t['reason']} ({t['decided_at']})")
                c1, c2, c3 = st.columns([1, 2, 1])
                decision = c1.selectbox("Decision", list(issues.ESCALATION_DECISIONS), key=f"esc_dec_{i}")
                reason = c2.text_input("Reason (required)", key=f"esc_reason_{i}")
                if c3.button("Save", key=f"esc_save_{i}"):
                    try:
                        issues.set_escalation_status(conn, principal, ticket_id=t["ticket_id"],
                                                     trace_id=t["trace_id"], ticket_timestamp=t["timestamp"],
                                                     status=decision, reason=reason)
                        st.success("Saved.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
    finally:
        conn.close()


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "issue:triage")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    st.title("🚨 Issues & Escalations")
    st.caption("Reports and decisions are stored for review only; they never change retrieval.")
    tab_reports, tab_esc = st.tabs(["Issue reports", "Escalation tickets"])
    with tab_reports:
        _reports_tab(principal)
    with tab_esc:
        _escalations_tab(principal)


main()
