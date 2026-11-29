"""Shared Streamlit pieces for the Knowledge Search (Worker) and Approved Knowledge (Reviewer) pages.

Render rule: record text can contain reviewer-written corrections, so every value from the store
goes through ``st.text`` (never into a markdown string). Labels and captions use fixed text or
system IDs only.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any, Dict, List, Optional

import streamlit as st

from project.portal.auth import Principal
from project.portal.services import knowledge

MACHINES = ["(any)", "cnc_lathe", "hydraulic_press", "injection_moulding", "conveyor_line", "air_compressor"]
BADGES = ["(any)", knowledge.APPROVED, knowledge.SEEDED]
BADGE_HELP = (
    "Seeded synthetic: one of the 400 generated episodes, not reviewed one by one. "
    "Reviewer-approved: written by the Review Queue when a reviewer approved it."
)


def _day_start(d: Optional[date]) -> Optional[str]:
    return datetime.combine(d, time.min, tzinfo=timezone.utc).isoformat() if d else None


def _day_end(d: Optional[date]) -> Optional[str]:
    return datetime.combine(d, time.max, tzinfo=timezone.utc).isoformat() if d else None


def search_form(key: str, *, default_badge: str = "(any)") -> Optional[Dict[str, Any]]:
    """Filters form. Returns the search arguments when submitted, else None."""
    with st.form(f"{key}_form"):
        query = st.text_input("Symptoms (ranked by similarity)", key=f"{key}_query",
                              placeholder="e.g. belt slipping under load")
        c1, c2, c3 = st.columns(3)
        machine = c1.selectbox("Machine type", MACHINES, key=f"{key}_machine")
        asset = c2.text_input("Asset ID", key=f"{key}_asset", placeholder="e.g. CNV-03")
        badge = c3.selectbox("Provenance", BADGES, index=BADGES.index(default_badge), key=f"{key}_badge",
                             help=BADGE_HELP)
        c4, c5, c6 = st.columns(3)
        text = c4.text_input("Root cause or fix contains", key=f"{key}_text")
        after = c5.date_input("Verified from", value=None, key=f"{key}_after")
        before = c6.date_input("Verified to", value=None, key=f"{key}_before")
        submitted = st.form_submit_button("Search")
    if not submitted:
        return None
    return {
        "query": query or None,
        "machine": None if machine == "(any)" else machine,
        "asset": asset or None,
        "badge": None if badge == "(any)" else badge,
        "text": text or None,
        "verified_after": _day_start(after),
        "verified_before": _day_end(before),
    }


def badge_line(item: Dict[str, Any]) -> None:
    if item["badge"] == knowledge.APPROVED:
        st.success("Reviewer-approved")
        st.text(f"Approved by: {item['reviewer']}")
    else:
        st.info("Seeded synthetic (not human-reviewed)")


def render_results(results: List[Dict[str, Any]], *, key: str) -> Optional[str]:
    """Show result cards. Returns the episode ID whose 'Details' button was pressed, if any."""
    if not results:
        st.info("No records match these filters.")
        return None
    st.caption(f"{len(results)} record(s). Similarity scores rank symptoms; they are not confidence.")
    chosen = None
    for i, item in enumerate(results):
        with st.container(border=True):
            badge_line(item)
            head = f"{item['episode_id']} | {item['machine_type']}"
            if item.get("machine_id"):
                head += f" | {item['machine_id']}"
            if item.get("similarity") is not None:
                head += f" | similarity {item['similarity']:.2f}"
            st.text(head)
            st.text("Symptoms: " + "; ".join(item["symptoms"]))
            st.text("Root cause: " + item["root_cause"])
            st.text(f"Verified: {item['verified_at']}")
            if st.button("Details", key=f"{key}_detail_{i}"):
                chosen = item["episode_id"]
    return chosen


def render_detail(principal: Principal, episode_id: str, *, show_provenance: bool) -> None:
    detail = knowledge.record_detail(principal, episode_id)
    if detail is None:
        st.warning("That record no longer exists.")
        return
    st.subheader("Record")
    st.text(f"{detail['episode_id']} | {detail['machine_type']} | {detail.get('machine_id') or 'no asset ID'}")
    badge_line(detail)
    st.text("Root cause: " + detail["root_cause"])
    st.text("Steps:\n" + "\n".join(f"{n}. {s}" for n, s in enumerate(detail["steps"], 1)))
    if detail["safety_warnings"]:
        st.text("Safety:\n" + "\n".join(f"- {w}" for w in detail["safety_warnings"]))
    if detail["tools"]:
        st.text("Tools: " + "; ".join(detail["tools"]))
    if detail["parts"]:
        st.text("Parts: " + "; ".join(detail["parts"]))
    if detail["failed_attempts"]:
        st.text("Failed attempts:\n" + "\n".join(
            f"- {fa.get('action')} -> {fa.get('outcome')} ({fa.get('why_failed')})" for fa in detail["failed_attempts"]))
    if not show_provenance:
        return
    p = detail["provenance"]
    st.subheader("Provenance")
    st.text(f"Capture: {p['capture_id']} ({p['source_type']})\nSource SHA-256: {p['source_sha256']}")
    st.text(f"Extraction model: {p.get('extraction_model') or 'not recorded'} | "
            f"prompt: {p.get('prompt_version') or 'not recorded'}")
    st.text("Reviewer-corrected fields: " + (", ".join(p["reviewer_supplied_fields"]) or "none"))
    st.text(f"Evidence spans: {len(p['evidence_spans'])}")
    for s in p["evidence_spans"][:10]:
        st.text(f"- {s.get('field_path')}: \"{s.get('quote')}\"")
    if p["entity_links"]:
        st.text("Entity links:\n" + "\n".join(
            f"- {l.get('kind')} '{l.get('raw')}' -> {l.get('entity_id') or '-'} ({l.get('status')})"
            for l in p["entity_links"]))
    else:
        st.text("Entity links: none recorded")
    st.caption("The review trail (claims and decisions) is on the Review History page.")
