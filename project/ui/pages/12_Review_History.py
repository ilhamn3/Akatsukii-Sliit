"""Review History (Reviewer): every queue decision and claim, with reviewer, time, corrections and reasons.

Reads `review_events` (through the review service) plus portal claim events. Read-only.
"""

from __future__ import annotations

import json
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
from project.portal.services import review  # noqa: E402

try:
    st.set_page_config(page_title="Review History", page_icon="🗂️", layout="wide")
except Exception:
    pass

ACTIONS = ["any", "APPROVED", "REJECTED", "APPROVE_FAILED", "ENQUEUED", "CLAIMED", "CLAIM_CLOSED"]


def _details(event) -> str:
    d = event.get("details") or {}
    if event["action"] == "APPROVED":
        parts = [f"episode {d.get('episode_id', '-')}"]
        if d.get("reviewer_supplied_fields"):
            parts.append("corrected: " + ", ".join(d["reviewer_supplied_fields"]))
        if d.get("note"):
            parts.append(f"note: {d['note']}")
        return "; ".join(parts)
    if event["action"] == "REJECTED":
        return f"reason: {d.get('reason', '-')}"
    return json.dumps(d, ensure_ascii=False)[:300] if d else ""


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "review:view")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    st.title("🗂️ Review History")
    st.caption("Decisions from the review queue's own audit log, plus claims made in the portal.")
    c1, c2, c3 = st.columns(3)
    action = c1.selectbox("Action", ACTIONS, key="rh_action")
    actor = c2.text_input("Reviewer (exact username)", key="rh_actor").strip()
    item = c3.text_input("Item ID", key="rh_item").strip()

    conn = get_portal_db()
    try:
        ensure_schema(conn)
        try:
            events = review.history(conn, principal, item_id=item or None, actor=actor or None,
                                    action=None if action == "any" else action)
        except Exception as exc:
            st.error(f"Review history unavailable: {exc}")
            return
    finally:
        conn.close()

    st.write(f"**Events:** {len(events)}")
    if not events:
        st.info("No review events match these filters.")
        return
    st.dataframe([{"time": e["ts"], "item": e["item_id"], "reviewer": e["actor"], "action": e["action"],
                   "details": _details(e), "trace": e.get("trace_id", "")} for e in events],
                 use_container_width=True)


main()
