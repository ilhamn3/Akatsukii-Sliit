"""Knowledge Search (Worker): search verified repair records, with a provenance badge on each."""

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
    st.set_page_config(page_title="Knowledge Search", page_icon="📚", layout="wide")
except Exception:
    pass


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "knowledge:view")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return
    assert principal is not None

    st.title("📚 Knowledge Search")
    st.caption("Search verified repair records. Read-only: searching never changes what the assistant retrieves.")

    args = kv.search_form("ks")
    if args is not None:
        try:
            st.session_state["ks_results"] = knowledge.search(principal, **args)
            st.session_state.pop("ks_detail", None)
        except ValueError as exc:
            st.error(str(exc))
    results = st.session_state.get("ks_results")
    if results is None:
        st.info("Enter symptoms or filters and press Search.")
        return
    chosen = kv.render_results(results, key="ks")
    if chosen:
        st.session_state["ks_detail"] = chosen
    if st.session_state.get("ks_detail"):
        st.divider()
        kv.render_detail(principal, st.session_state["ks_detail"], show_provenance=False)


main()
