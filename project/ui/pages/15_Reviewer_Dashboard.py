"""Reviewer Dashboard: queue and decision numbers, my open claims, recent decisions.

Every number comes from the review queue's own records (`review_items`, `review_events`) and the
portal's claims, through `project.portal.services.review`. Read-only; decisions are made on the
Review Queue page.
"""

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
from project.portal.services import review  # noqa: E402
from project.ui import theme  # noqa: E402

try:
    st.set_page_config(page_title="Reviewer Dashboard", page_icon="🧭", layout="wide")
except Exception:
    pass


def _duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "-"
    return f"{seconds / 60:.0f} min" if seconds < 3600 else f"{seconds / 3600:.1f} h"


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "review:view")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    theme.section_header("REVIEWER WORKSPACE // APPROVAL DESK")
    st.title("🧭 Reviewer Dashboard")
    st.caption("From the review queue's own records and the portal's claims. Decide items on the Review Queue page.")
    conn = get_portal_db()
    try:
        ensure_schema(conn)
        try:
            dash = review.dashboard(conn, principal)
            mine = review.list_queue(conn, principal, status="pending", claimed="mine")
        except Exception as exc:
            st.error(f"Review queue unavailable: {exc}")
            return
    finally:
        conn.close()

    c = st.columns(3)
    c[0].metric("Pending reviews", dash["pending"])
    c[1].metric("Claimed by me", dash["claimed_by_me"])
    c[2].metric("Decisions by me", dash["completed_by_me"])
    c = st.columns(3)
    c[0].metric("Approved (all reviewers)", dash["approved"])
    c[1].metric("Rejected (all reviewers)", dash["rejected"])
    c[2].metric("Median time to decision", _duration(dash["median_decision_seconds"]))

    theme.section_header("MY OPEN CLAIMS")
    if not mine:
        st.text("no data yet")
    else:
        st.dataframe([{"item": r["item_id"], "machine": r["machine_type"], "title": r["title"],
                       "blocking issues": r["blocking"], "submitted by": r["submitted_by"] or "-"} for r in mine],
                     use_container_width=True)

    c_left, c_right = st.columns([1.5, 1])
    with c_left:
        theme.section_header("RECENT DECISIONS")
        if not dash["recent"]:
            st.text("no data yet")
        else:
            st.dataframe([{"item": r["item_id"], "decision": r["status"], "by": r["decided_by"],
                           "at": (r["decided_at"] or "")[:16], "note / reason": r["decision_note"] or "-",
                           "title": r["title"]} for r in dash["recent"]], use_container_width=True)
    with c_right:
        theme.section_header("DECISIONS BY DAY")
        dec_days = Counter((r.get("decided_at") or "")[:10] for r in dash["recent"] if r.get("decided_at"))
        if dec_days:
            st.bar_chart({"decisions": dict(sorted(dec_days.items()))})
        else:
            st.text("no data yet")


main()
