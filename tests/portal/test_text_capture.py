"""Tests for project.portal.text_capture (form -> text CaptureResult -> canned A2 response)."""

from __future__ import annotations

import re

import pytest

from project.agents.a2_extraction import ExtractionAgent
from project.core.llm import FakeLLM
from project.core.state import create_initial_state
from project.core.trace import TraceLogger
from project.portal import text_capture as tc

FORM = {
    "machine_type": "cnc_lathe",
    "asset_id": "LATHE-03",
    "symptoms": "spindle housing too hot to touch\nthermal alarm ALM-410 after two hours",
    "root_cause": "clogged filter in the spindle chiller",
    "steps": ["Lock out and tag out the lathe", "Remove and clean the chiller filter"],
    "safety_precautions": ["Isolate electrical power before opening the chiller"],
    "failed_attempts": [{"action": "Replaced the thermal sensor", "outcome": "alarm returned",
                         "why_failed": "the sensor was not at fault"}],
    "outcome": "spindle ran cool for a full shift",
    "notes": "Second time this month. Check the filter weekly.",
}


def test_normalize_rejects_bad_forms():
    with pytest.raises(ValueError, match="Machine type is required"):
        tc.normalize_form({"symptoms": ["x"]})
    with pytest.raises(ValueError, match="Unknown machine type"):
        tc.normalize_form({"machine_type": "toaster", "symptoms": ["x"]})
    with pytest.raises(ValueError, match="Describe the problem"):
        tc.normalize_form({"machine_type": "cnc_lathe", "tools": ["wrench"]})
    with pytest.raises(ValueError, match="control characters"):
        tc.normalize_form({"machine_type": "cnc_lathe", "root_cause": "bad\x07value"})
    with pytest.raises(ValueError, match="needs the action"):
        tc.normalize_form({"machine_type": "cnc_lathe", "root_cause": "loose belt",
                           "failed_attempts": [{"outcome": "still slipped"}]})
    assert tc.normalize_form({"machine_type": "cnc_lathe", "symptoms": "  a \n\n b "})["symptoms"] == ["a", "b"]


def test_capture_has_one_labelled_segment_per_value_and_a3_style_ids():
    capture = tc.text_to_capture(FORM, submitter_id=7)
    assert capture.media_type == "text" and not capture.review_required
    ids = [s.evidence_id for s in capture.segments]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(rf"{capture.capture_id}-S\d{{4}}", i) for i in ids)  # A3 _segment_index
    texts = [s.text for s in capture.segments]
    assert "Symptom: spindle housing too hot to touch" in texts
    assert "Repair step 2: Remove and clean the chiller filter" in texts
    assert "Why it failed: the sensor was not at fault" in texts
    assert "Note: Second time this month." in texts


def test_source_hash_depends_on_content_and_submitter():
    a = tc.text_to_capture(FORM, submitter_id=1)
    assert a.source_sha256 == tc.text_to_capture(dict(FORM), submitter_id=1).source_sha256
    assert a.source_sha256 != tc.text_to_capture(FORM, submitter_id=2).source_sha256
    assert a.source_sha256 != tc.text_to_capture({**FORM, "root_cause": "loose hose"}, submitter_id=1).source_sha256
    # The chat trace link is metadata, not content.
    assert a.source_sha256 == tc.text_to_capture({**FORM, "source_trace_id": "TR-1"}, submitter_id=1).source_sha256


def test_canned_extraction_passes_the_real_agent_2_quote_check(tmp_path):
    capture = tc.text_to_capture(FORM, submitter_id=1)
    state = create_initial_state("")
    state["capture_result"] = capture.model_dump(mode="json")
    client = FakeLLM(canned_response=tc.canned_extraction(FORM, capture))
    out = ExtractionAgent(client, TraceLogger(str(tmp_path / "a2.jsonl"))).run(state)
    draft = out["draft_record"]
    assert draft is not None, out.get("errors")
    ex = draft["extraction"]
    assert ex["root_cause"]["value"] == "clogged filter in the spindle chiller"
    assert [s["value"] for s in ex["steps"]] == FORM["steps"]
    assert ex["failed_attempts"][0]["why_failed"]["value"] == "the sensor was not at fault"
    assert ex["machine_id"]["value"] == "LATHE-03"
    assert "offline_fixture_output" in draft["review_reasons"]  # The queue shows this as fixture output.
    assert all(span["quote"] for span in draft["evidence"])
