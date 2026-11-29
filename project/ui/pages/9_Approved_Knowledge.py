"""Approved Knowledge (Reviewer): verified records with full provenance and reviewer corrections."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Optional

import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.portal.auth import Principal  # noqa: E402
from project.portal.rbac import AuthorizationError, require  # noqa: E402
from project.portal.services import knowledge  # noqa: E402
from project.ui import knowledge_view as kv  # noqa: E402

try:
    st.set_page_config(page_title="Approved Knowledge", page_icon="✅", layout="wide")
except Exception:
    pass


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "review:view")
        require(principal, "knowledge:view")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    st.title("✅ Approved Knowledge")
    st.caption("Records in the knowledge store, with provenance. Defaults to reviewer-approved records; "
               "switch Provenance to (any) to include the seeded synthetic episodes.")

    args = kv.search_form("ak", default_badge=knowledge.APPROVED)
    if args is None and "ak_results" not in st.session_state:
        # first visit: show reviewer-approved records without waiting for a click
        args = {"badge": knowledge.APPROVED}
    if args is not None:
        try:
            st.session_state["ak_results"] = knowledge.search(principal, **args)
            st.session_state.pop("ak_detail", None)
        except ValueError as exc:
            st.error(str(exc))
    chosen = kv.render_results(st.session_state.get("ak_results") or [], key="ak")
    if chosen:
        st.session_state["ak_detail"] = chosen
    if st.session_state.get("ak_detail"):
        st.divider()
        kv.render_detail(principal, st.session_state["ak_detail"], show_provenance=True)


main()
