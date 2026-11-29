"""Portal Roadmap page (Planned, not built — visible to all three roles)."""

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

try:
    st.set_page_config(page_title="Roadmap", page_icon="🗺️", layout="wide")
except Exception:
    pass

PLANNED_ITEMS = [
    "Saved unpublished correction drafts with multiple versions",
    "Archiving or marking knowledge outdated (changes retrieval; needs a test that results are identical when nothing is archived)",
    "Image and document attachments",
    "Single sign-on (st.login)",
    "Per-machine reviewer scope and two-person approval",
    "Editable settings",
    "Recording the store revision in run_meta.json",
    "Isolating test fixtures from the real logs/",
]


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "knowledge:view")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    st.title("🗺️ Portal Roadmap (Planned, Not Built)")
    st.subheader("Planned, not built")
    for item in PLANNED_ITEMS:
        st.text(f"• {item}")

    st.divider()
    st.subheader("Rejected")
    st.text("Rejected: per-user permission editing (three fixed roles). Admin has no approval rights.")


main()
