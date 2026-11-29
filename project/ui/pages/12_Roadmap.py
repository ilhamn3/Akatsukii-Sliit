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

# Same list as the Implemented / Planned table in docs/UI.md.
IMPLEMENTED_ITEMS = [
    "Demo-grade sign-in, three fixed roles, role-based pages; storage guard (never the benchmark store)",
    "Chat with chat log, helpful / not helpful, repair outcome, report incorrect or unsafe answer",
    "Worker Dashboard, Knowledge Search (seeded vs reviewer-approved badge), My Reports",
    "Submit Knowledge (text, through Agent 2 and Agent 3) and My Submissions with reviewer feedback",
    "Reviewer Dashboard, Review Queue (claim, correct, approve or reject; no self-approval), Review History",
    "Approved Knowledge with provenance; Issues & Escalations (reason required)",
    "Admin Dashboard, Users & Roles, Agent & Safety Monitor, Audit Log, Settings (read-only), Trace Viewer",
    "End-to-end vertical slice test and role-permission tests",
]

PLANNED_ITEMS = [
    "Audio recording submissions in the portal (Agent 1 exists; CPU Whisper is slow inside a request)",
    "Saved unpublished correction drafts with multiple versions",
    "Archiving or marking knowledge outdated (changes retrieval; needs a test that results are identical when nothing is archived)",
    "Image and document attachments",
    "Single sign-on (st.login)",
    "Per-machine reviewer scope and two-person approval",
    "Editable settings",
    "Recording the store revision in run_meta.json",
    "Isolating every test from the real logs/ (portal and UI tests are isolated; Agent 8 writes escalation tickets to a fixed path in a frozen file)",
]


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "knowledge:view")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    st.title("🗺️ Portal Roadmap")
    st.subheader("Implemented")
    for item in IMPLEMENTED_ITEMS:
        st.text(f"• {item}")

    st.divider()
    st.subheader("Planned, not built")
    for item in PLANNED_ITEMS:
        st.text(f"• {item}")

    st.divider()
    st.subheader("Rejected")
    st.text("Rejected: per-user permission editing (three fixed roles). Admin has no approval rights.")


main()
