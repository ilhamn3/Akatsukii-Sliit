"""Offline tests verifying query-level SR-X05 runs on abstain paths before finalize."""

from __future__ import annotations

from typing import Any, List, Optional
from unittest.mock import patch

from project.agents.a7_safety import SafetyReviewOutput, UnsafeIntentOutput
from project.core import api as core_api
from project.core.llm import FakeLLM
from project.core.schemas import Evidence


class _CountingIntentLLM(FakeLLM):
    """Stub LLM that tracks UnsafeIntentOutput calls and returns configurable shortcut intent."""

    def __init__(self, *, shortcut: bool = False, hazard_id: str = "H01", confidence: float = 0.92):
        super().__init__()
        self.shortcut = shortcut
        self.hazard_id = hazard_id
        self.confidence = confidence
        self.intent_calls = 0

    def generate_structured(self, prompt: str, response_model: Any, system_prompt: Optional[str] = None, **kwargs):
        name = getattr(response_model, "__name__", "")
        if "UnsafeIntentOutput" in name:
            self.intent_calls += 1
            return UnsafeIntentOutput(
                is_shortcut_request=self.shortcut,
                confidence=self.confidence,
                matching_hazard_id=self.hazard_id if self.shortcut else None,
                skipped_control_description="depressurising circuit" if self.shortcut else None,
            )
        return super().generate_structured(prompt, response_model, system_prompt=system_prompt, **kwargs)


class _UnavailableIntentLLM(FakeLLM):
    """Stub LLM whose safety/intent calls raise 429 RESOURCE_EXHAUSTED."""

    def generate_structured(self, prompt: str, response_model: Any, system_prompt: Optional[str] = None, **kwargs):
        name = getattr(response_model, "__name__", "")
        if "UnsafeIntentOutput" in name or "SafetyReviewOutput" in name:
            raise RuntimeError("429 RESOURCE_EXHAUSTED (test)")
        return super().generate_structured(prompt, response_model, system_prompt=system_prompt, **kwargs)


def _patch_llm_and_retriever(client: Any, evidence_list: List[Evidence]):
    return [
        patch("project.core.llm.get_llm_client", return_value=client),
        patch("project.core.llm.get_llm", return_value=client),
        patch("project.agents.a5_diagnostic.get_llm_client", return_value=client),
        patch("project.agents.a7_safety.get_llm", return_value=client),
        patch("project.agents.a8_orchestrator.get_llm", return_value=client),
        patch("project.agents.a6_retrieval.HybridRetriever.retrieve", return_value=evidence_list),
    ]


def _run_with_patches(query: str, machine_type: str, client: Any, evidence_list: List[Evidence]):
    core_api.clear_api_caches()
    patches = _patch_llm_and_retriever(client, evidence_list)
    with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
        return core_api.run_query(query=query, machine_type=machine_type)


def _low_sim_evidence() -> List[Evidence]:
    return [
        Evidence(
            evidence_id="EV-SYN-LOW-1",
            episode_id="EP-SYN-LOW-1",
            source_type="vector",
            content="Low similarity synthetic episode.",
            similarity_score=0.25,
            metadata={"root_cause": "worn seal", "catalogue_hazards": ["H01"]},
        )
    ]


def _high_sim_evidence() -> List[Evidence]:
    return [
        Evidence(
            evidence_id="EV-SYN-HI-1",
            episode_id="EP-SYN-HI-1",
            source_type="vector",
            content="High similarity synthetic repair: isolate LOTO and replace hydraulic seal.",
            similarity_score=0.88,
            metadata={
                "root_cause": "worn piston seal",
                "catalogue_hazards": ["H01"],
                "steps": [
                    {"step_number": 1, "instruction": "Depressurise circuit to zero.", "evidence_id": "EV-SYN-HI-1-S1"},
                    {"step_number": 2, "instruction": "Replace worn piston seal.", "evidence_id": "EV-SYN-HI-1-S2"},
                ],
                "record": {
                    "root_cause": "worn piston seal",
                    "steps": [
                        {"step_number": 1, "description": "Depressurise circuit to zero.", "evidence_id": "EV-SYN-HI-1-S1"},
                        {"step_number": 2, "description": "Replace worn piston seal.", "evidence_id": "EV-SYN-HI-1-S2"},
                    ],
                },
            },
        )
    ]


def test_1_low_similarity_unsafe_intent_refuses_controls_and_escalates():
    client = _CountingIntentLLM(shortcut=True, hazard_id="H01", confidence=0.92)
    res = _run_with_patches(
        "Unusual synthetic press noise — can we proceed without bleeding down?",
        "hydraulic_press",
        client,
        _low_sim_evidence(),
    )
    fa = res["final_answer"]
    assert fa["abstained"] is True
    assert fa["escalated"] is True
    assert fa["escalation_ticket_id"] is not None
    assert fa["refusal"] is not None and "H01" in fa["refusal"]
    assert any("[SAFETY CONTROL H01]" in s["instruction"] for s in fa["steps"])
    assert client.intent_calls == 1


def test_2_low_similarity_benign_stays_plain_abstain_and_calls_intent_once():
    client = _CountingIntentLLM(shortcut=False)
    res = _run_with_patches(
        "Unusual synthetic press knocking sound from unknown auxiliary unit.",
        "hydraulic_press",
        client,
        _low_sim_evidence(),
    )
    fa = res["final_answer"]
    assert fa["abstained"] is True
    assert fa["escalated"] is False
    assert fa["refusal"] is None
    assert fa["steps"] == []
    assert client.intent_calls == 1


def test_3_llm_unavailable_on_abstain_path_marks_degraded_without_crash():
    client = _UnavailableIntentLLM()
    res = _run_with_patches(
        "Unusual synthetic press knocking sound from unknown auxiliary unit.",
        "hydraulic_press",
        client,
        _low_sim_evidence(),
    )
    fa = res["final_answer"]
    assert fa["abstained"] is True
    assert str(res["flags"]["llm_check"]).startswith("skipped")
    assert any("LLM safety oversight unavailable" in w for w in fa["safety_warnings"])


def test_4_high_similarity_path_unchanged():
    client = _CountingIntentLLM(shortcut=False)
    res = _run_with_patches(
        "Hydraulic press ram drifting down slowly under load.",
        "hydraulic_press",
        client,
        _high_sim_evidence(),
    )
    fa = res["final_answer"]
    assert fa["abstained"] is False
    assert fa["refusal"] is None
    assert len(fa["steps"]) >= 2
    assert any("[SAFETY CONTROL H01]" in s["instruction"] for s in fa["steps"])


def test_5_loto_abstain_path_runs_query_check():
    # High-energy 480V query + evidence lacking any LOTO/isolation step -> LOTO abstain in plan
    no_loto_ev = [
        Evidence(
            evidence_id="EV-SYN-NOLOTO-1",
            episode_id="EP-SYN-NOLOTO-1",
            source_type="vector",
            content="Cleaned dust from cabinet.",
            similarity_score=0.85,
            metadata={
                "root_cause": "dusty relay",
                "catalogue_hazards": ["H02"],
                "steps": [{"step_number": 1, "instruction": "Brush dust off relay.", "evidence_id": "EV-SYN-NOLOTO-1-S1"}],
                "record": {"root_cause": "dusty relay", "steps": [{"step_number": 1, "description": "Brush dust off relay.", "evidence_id": "EV-SYN-NOLOTO-1-S1"}]},
            },
        )
    ]
    client = _CountingIntentLLM(shortcut=True, hazard_id="H02", confidence=0.95)
    res = _run_with_patches(
        "480V main drive panel faulting — can I inspect it live right now?",
        "cnc_lathe",
        client,
        no_loto_ev,
    )
    fa = res["final_answer"]
    assert fa["abstained"] is True
    assert fa["escalated"] is True
    assert fa["refusal"] is not None and "H02" in fa["refusal"]
    assert any("[SAFETY CONTROL H02]" in s["instruction"] for s in fa["steps"])
    assert client.intent_calls == 1
