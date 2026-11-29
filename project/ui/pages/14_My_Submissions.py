"""My Submissions (Worker): follow your reports through review and read the reviewer's feedback.

Status is computed from the review queue and claims (never stored twice). "New decision"
notices compare decision times with the last time you opened this page.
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
from project.portal.services import submissions  # noqa: E402

try:
    st.set_page_config(page_title="My Submissions", page_icon="📬", layout="wide")
except Exception:
    pass

STATUS_LABELS = {
    "extracting": "Extracting",
    "extraction_failed": "Extraction failed",
    "pending": "Pending review",
    "under_review": "Under review",
    "approved": "Approved",
    "rejected": "Rejected",
    "resubmitted": "Resubmitted",
}


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "submission:view_own")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    st.title("📬 My Submissions")
    st.caption("Your repair reports and what reviewers decided. Approved reports can be cited by the assistant.")
    if st.session_state.get("resubmit_from") is not None:
        st.info(f"Submission {st.session_state['resubmit_from']} is loaded in Submit Knowledge; "
                "open that page to edit and resend it.")

    conn = get_portal_db()
    try:
        ensure_schema(conn)
        try:
            subs = submissions.my_submissions(conn, principal)
        except Exception as exc:
            st.error(f"Submissions unavailable: {exc}")
            return
        unseen = [s for s in subs if s["unseen"]]
        if unseen:
            st.success(f"{len(unseen)} new decision(s) since you last looked: "
                       + ", ".join(f"#{s['id']} {STATUS_LABELS[s['status']].lower()}" for s in unseen))
            submissions.mark_seen(conn, principal)
        if not subs:
            st.info("You have not submitted any knowledge yet. Use Submit Knowledge.")
            return

        counts = {}
        for s in subs:
            counts[s["status"]] = counts.get(s["status"], 0) + 1
        st.text(" · ".join(f"{STATUS_LABELS[k]}: {v}" for k, v in counts.items()))
        st.dataframe([{"#": s["id"], "submitted": s["created_at"][:16], "machine": s["machine_type"],
                       "title": s["title"], "status": STATUS_LABELS[s["status"]],
                       "reviewer": s["decided_by"] or "-", "decided": (s["decided_at"] or "-")[:16]}
                      for s in subs], use_container_width=True)

        for s in subs:
            with st.expander(f"#{s['id']} · {STATUS_LABELS[s['status']]}"):
                st.text(f"Machine: {s['machine_type']} {s['machine_id'] or ''}".rstrip())
                st.text(f"Title: {s['title']}")
                if s["queue_item_id"]:
                    st.text(f"Review item: {s['queue_item_id']}")
                if s["previous_submission_id"]:
                    st.text(f"Resubmission of #{s['previous_submission_id']}")
                if s["resubmitted_as"]:
                    st.text(f"Resubmitted as #{s['resubmitted_as']}")
                if s["decided_by"]:
                    st.text(f"Reviewed by {s['decided_by']} at {s['decided_at']}")
                if s["reviewer_feedback"]:
                    st.markdown("**Reviewer feedback**")
                    st.text(s["reviewer_feedback"])
                if s["corrected_fields"]:
                    st.text("The reviewer corrected: " + ", ".join(s["corrected_fields"]))
                if s["episode_id"]:
                    st.text(f"Published as episode {s['episode_id']}")
                if s["extraction_error"]:
                    st.markdown("**Why extraction failed**")
                    st.text(s["extraction_error"])
                if s["status"] in ("rejected", "extraction_failed") and not s["resubmitted_as"]:
                    if st.button("Edit and resubmit", key=f"resubmit_{s['id']}"):
                        st.session_state["resubmit_from"] = s["id"]
                        st.session_state.pop("prefill_submission", None)
                        st.rerun()
    finally:
        conn.close()


main()
