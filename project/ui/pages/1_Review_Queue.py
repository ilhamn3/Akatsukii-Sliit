"""Review Queue (Reviewer): list, filter and claim drafts; correct, approve or reject them.

Calls `project.portal.services.review` only (no store or queue imports). Decisions go
through the unchanged `ReviewQueue.approve/reject`, so the queue still refuses unresolved
blocking issues and keeps the original draft. The reviewer recorded in the audit trail and
in `verified_by` is the signed-in account; there is no name box. A decision needs your own
claim, and you cannot review your own submission.

User-written and extracted text is shown with `st.text` (never inside markdown).
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.core.validation_schemas import ReviewBlocked  # noqa: E402
from project.portal.auth import Principal  # noqa: E402
from project.portal.db import ensure_schema, get_portal_db  # noqa: E402
from project.portal.rbac import AuthorizationError, has_permission, require  # noqa: E402
from project.portal.services import review, submissions  # noqa: E402
from project.ui import theme  # noqa: E402

try:
    st.set_page_config(page_title="Review Queue", page_icon="📝", layout="wide")
except Exception:
    pass

SCALARS = (("machine_type", "Machine type"), ("machine_id", "Asset / machine ID"), ("root_cause", "Root cause"),
           ("outcome", "Outcome"))
LISTS = (("symptoms", "Symptoms"), ("steps", "Repair steps"), ("tools", "Tools"), ("parts", "Parts"),
         ("safety_warnings", "Safety precautions"))
CHILDREN = (("action", "Tried"), ("outcome", "Result"), ("why_failed", "Why it failed"))


def _duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "-"
    if seconds < 3600:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


def _fact_text(view: Optional[Dict[str, Any]]) -> str:
    if view is None:
        return "(unknown)"
    quotes = " | ".join(f'"{q}"' for q in view["quotes"])
    return view["value"] + (f"   [quote: {quotes}]" if quotes else "")


def _render_facts(sections: List[Dict[str, Any]]) -> None:
    for section in sections:
        st.markdown(f"**{section['label']}**")
        items = section["items"]
        if not items:
            st.text("(none extracted)")
        elif section["kind"] == "attempts":
            for idx, attempt in enumerate(items, start=1):
                st.text(f"Attempt {idx}: " + "; ".join(
                    f"{label}: {_fact_text(attempt[child])}" for child, label in CHILDREN))
        else:
            for view in items:
                st.text(("- " if section["kind"] == "list" else "") + _fact_text(view))


def _issue_line(issue: Dict[str, Any]) -> str:
    return f"{issue.get('code')} ({issue.get('field_path') or '-'}): {issue.get('message')}"


def _editor(item_id: str, fields: Dict[str, Any], targets: List[str]) -> Dict[str, Any]:
    """Full-field editor prefilled with the draft. Fields with a blocking issue are marked."""
    edits: Dict[str, Any] = {}

    def label(key: str, text: str) -> str:
        return text + (" (blocking issue: fill in or confirm)" if key in targets else "")

    for key, text in SCALARS:
        edits[key] = st.text_input(label(key, text), value=fields.get(key) or "", key=f"edit_{item_id}_{key}")
    for key, text in LISTS:
        edits[key] = st.text_area(label(key, text) + ", one per line", value="\n".join(fields.get(key) or []),
                                  key=f"edit_{item_id}_{key}")
    attempts = []
    for idx, attempt in enumerate(fields.get("failed_attempts") or []):
        st.markdown(f"**Failed attempt {idx + 1}**")
        row = {}
        for child, text in CHILDREN:
            key = f"failed_attempts.{idx}.{child}"
            row[child] = st.text_input(label(key, text), value=attempt.get(child) or "", key=f"edit_{item_id}_{key}")
        attempts.append(row)
    if attempts:
        edits["failed_attempts"] = attempts
    return edits


def _set_feedback(kind: str, message: str) -> None:
    st.session_state["review_feedback"] = (kind, message)


def _render_detail(conn, principal: Principal, item_id: str) -> None:
    detail = review.item_detail(conn, principal, item_id)
    if detail is None:
        st.warning("That item no longer exists.")
        return
    item, claim = detail["item"], detail["claim"]
    status = item["status"]
    mine = bool(claim and claim["reviewer_id"] == principal.user_id)

    with st.container(border=True):
        st.subheader(f"{item_id} · episode {item['episode_id']}")
        st.text(f"Status: {status} · Priority: {item['priority']} · "
                f"Confidence: {detail['confidence_label'].replace('`', '')}")
        sub = detail["submitter"]
        if sub:
            st.text(f"Submitted by {sub['username']} on {sub['created_at']} (submission {sub['submission_id']})")
            if sub.get("source_trace_id"):
                st.text(f"Started from chat answer {sub['source_trace_id']}")
        else:
            st.text("Not submitted through the portal (queued by Pipeline A directly).")
        prev = detail["previous_submission"]
        if prev:
            st.text(f"Resubmission of submission {prev['id']} ({prev['status']}); "
                    f"earlier decision by {prev['decided_by'] or '-'}: {prev['decision_note'] or '-'}")
        if detail["is_own"]:
            st.warning("This is your own submission. Another reviewer must review it.")

        draft = item["draft"]
        for level, message in detail["flags"]:
            (st.error if level == "error" else st.warning)(message)
        st.text(f"Capture {draft.get('capture_id', '-')} · source {draft.get('source_type', '-')} · "
                f"model {draft.get('model', '-')} · prompt {draft.get('prompt_version', '-')}")
        st.text("Review reasons: " + (", ".join(draft.get("review_reasons") or []) or "(none)"))
        st.text("Missing fields: " + (", ".join(draft.get("missing_fields") or []) or "(none)"))

        st.markdown("**Extracted facts (approving publishes every field below)**")
        _render_facts(detail["sections"])

        if detail["blocking"]:
            st.error("Blocking validation issues")
            for issue in detail["blocking"]:
                st.text("- " + _issue_line(issue))
        if detail["warnings"]:
            st.warning("Warnings")
            for issue in detail["warnings"]:
                st.text("- " + _issue_line(issue))

        if status != "pending":
            st.info(f"Decided: {status}")
            st.text(f"By {item.get('decided_by') or '-'} at {item.get('decided_at') or '-'}")
            st.text(f"Note / reason: {item.get('decision_note') or '-'}")
        else:
            _render_actions(conn, principal, detail, mine)

        st.markdown("**History**")
        events = detail["events"]
        if events:
            st.dataframe([{"time": e["ts"], "actor": e["actor"], "action": e["action"],
                           "details": json.dumps(e.get("details") or {}, ensure_ascii=False)[:300]}
                          for e in events], use_container_width=True)
        else:
            st.text("(no events)")


def _render_actions(conn, principal: Principal, detail: Dict[str, Any], mine: bool) -> None:
    item_id, claim = detail["item"]["item_id"], detail["claim"]
    if detail["is_own"]:
        return
    if claim is None:
        st.text("Not claimed. Claim the item to correct, approve or reject it.")
        if has_permission(principal, "review:claim") and st.button("Claim for review", key=f"claim_{item_id}"):
            try:
                review.claim(conn, principal, item_id)
                _set_feedback("success", f"You claimed {item_id}.")
            except (ValueError, AuthorizationError, KeyError) as exc:
                _set_feedback("error", f"Could not claim {item_id}: {exc}")
            st.rerun()
        return
    if not mine:
        st.text(f"Claimed by {claim['reviewer']} since {claim['since']}.")
        return

    st.text(f"You claimed this item at {claim['since']}.")
    if st.button("Release claim", key=f"release_{item_id}"):
        review.release(conn, principal, item_id)
        _set_feedback("success", f"Released {item_id}.")
        st.rerun()

    st.markdown("**Correct and approve**")
    st.caption("Edit any field. Changed fields, and fields with a blocking issue, are recorded as "
               "reviewer-supplied in the record's provenance. The original draft is kept unchanged.")
    unfixable = detail["uncorrectable"]
    edits = _editor(item_id, detail["fields"], detail["targets"])
    corrections = review.corrections_from_edits(detail["item"], edits)
    unresolved = review.unresolved_blocking(detail["item"], corrections)
    st.text("Reviewer-supplied fields: " + (", ".join(sorted(corrections)) or "(none)"))
    if unfixable:
        st.error("This draft has blocking issues no correction can resolve ("
                 + ", ".join(i.get("code", "?") for i in unfixable) + "). It can only be rejected.")
    elif unresolved:
        st.warning("Approve stays disabled until these are filled in: "
                   + ", ".join(i.get("field_path") or i.get("code", "?") for i in unresolved))
    note = st.text_input("Approval note (optional)", key=f"note_{item_id}")
    confirm = st.checkbox("I confirm this record is technically accurate and safe to publish",
                          key=f"confirm_{item_id}")
    if st.button("✅ Approve & Publish", key=f"approve_{item_id}",
                 disabled=bool(unfixable or unresolved) or not confirm):
        try:
            episode = review.approve_with_corrections(conn, principal, item_id, corrections,
                                                      note=note.strip() or None)
            _set_feedback("success", f"Approved {item_id}; published episode {episode['episode_id']}.")
            st.rerun()
        except ReviewBlocked as exc:
            st.error("Approval refused; still blocking: "
                     + ", ".join(f"{i.code}@{i.field_path or '-'}" for i in exc.issues))
        except (ValueError, AuthorizationError, KeyError) as exc:
            st.error(f"Approval failed: {exc}")

    st.markdown("**Reject**")
    reason = st.text_area("Rejection reason (required, shown to the submitter)", key=f"reason_{item_id}")
    if st.button("❌ Reject", key=f"reject_{item_id}", disabled=len(reason.strip()) < 3):
        try:
            review.reject(conn, principal, item_id, reason)
            _set_feedback("success", f"Rejected {item_id}.")
            st.rerun()
        except (ValueError, AuthorizationError, KeyError) as exc:
            st.error(f"Rejection failed: {exc}")


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "review:view")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    theme.section_header("REVIEWER WORKSPACE // REVIEW QUEUE")
    st.title("📝 Review Queue")
    st.caption(f"Signed in as {principal.username}: decisions are recorded under this account. Approving "
               "publishes the record to the knowledge store the chat answers from.")

    feedback = st.session_state.pop("review_feedback", None)
    if feedback:
        (st.success if feedback[0] == "success" else st.error)(feedback[1])

    conn = get_portal_db()
    try:
        ensure_schema(conn)
        try:
            dash = review.dashboard(conn, principal)
        except Exception as exc:
            st.error(f"Review queue unavailable: {exc}")
            return
        cols = st.columns(6)
        for col, (label, value, acc) in zip(cols, (
                ("Pending", dash["pending"], "reviewer"),
                ("Claimed by me", dash["claimed_by_me"], "info"),
                ("Completed by me", dash["completed_by_me"], "reviewer"),
                ("Approved", dash["approved"], "success"),
                ("Rejected", dash["rejected"], "danger" if dash["rejected"] else "neutral"),
                ("Median decision", _duration(dash["median_decision_seconds"]), "neutral"))):
            with col:
                theme.card(label, value, accent=acc)

        f1, f2, f3, f4, f5 = st.columns(5)
        status = f1.selectbox("Status", ["pending", "approved", "rejected", "all"], key="rq_status")
        priority = f2.selectbox("Priority", ["any", "low_confidence", "standard"], key="rq_priority")
        machine = f3.selectbox("Machine", ["any"] + submissions.machine_types(), key="rq_machine")
        claimed = f4.selectbox("Claimed", list(review.CLAIM_FILTERS), key="rq_claimed")
        sort = f5.selectbox("Sort", list(review.SORTS), key="rq_sort")
        search = st.text_input("Search (item, episode, title, asset, submitter)", key="rq_search")

        rows = review.list_queue(conn, principal, status=None if status == "all" else status,
                                 priority=None if priority == "any" else priority,
                                 machine=None if machine == "any" else machine,
                                 claimed=claimed, search=search, sort=sort)
        st.write(f"**Items:** {len(rows)}")
        if not rows:
            st.info("No review items match these filters.")
            return
        st.dataframe([{"item": r["item_id"], "status": r["status"], "priority": r["priority"],
                       "confidence": round(r["confidence"], 2), "machine": r["machine_type"],
                       "title": r["title"], "blocking": r["blocking"], "submitted by": r["submitted_by"] or "-",
                       "claimed by": r["claimed_by"] or "-", "created": r["created_at"][:16]} for r in rows],
                     use_container_width=True)
        ids = [r["item_id"] for r in rows]
        selected = st.selectbox("Open item", ids, key="rq_selected")
        if selected:
            _render_detail(conn, principal, selected)
    finally:
        conn.close()


main()
