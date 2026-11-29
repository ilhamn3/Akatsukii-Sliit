"""Tests for project.portal.services.knowledge (read-only search over a small real store)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from project.portal.auth import Principal
from project.portal.rbac import AuthorizationError
from project.portal.services import knowledge
from project.store.knowledge_store import KnowledgeStore
from project.store.models import VerifiedEpisode

FIXTURE = Path(__file__).parents[1] / "fixtures" / "store" / "verified_episodes.json"
WORKER = Principal(user_id=1, username="w1", role="Worker")
REVIEWER = Principal(user_id=2, username="r1", role="Reviewer")
ADMIN = Principal(user_id=3, username="a1", role="Admin")


class TinyEmbedder:
    """Same idea as tests/store: no model download."""
    model_id = "test-only-tiny-v1"
    dimension = 3

    def encode(self, texts):
        return np.array([[float("belt" in t.lower()), float("heat" in t.lower()), 0.1] for t in texts],
                        dtype=np.float32)


@pytest.fixture
def store(tmp_path, monkeypatch):
    from project.core.trace import TraceLogger
    monkeypatch.setattr(TraceLogger, "_instance", TraceLogger(str(tmp_path / "trace.jsonl")))
    ks = KnowledgeStore(db_path=tmp_path / "store" / "repairs.sqlite3", embedder=TinyEmbedder())
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for e in raw:
        ks.put_verified(VerifiedEpisode.model_validate(e), trace_id="TR-TEST-SEED")
    # a record approved by a reviewer: newer, with a field the reviewer corrected
    approved = json.loads(json.dumps(raw[0]))
    approved.update(episode_id="APPROVED-CONVEYOR-02", verified_by="r1", verified_at="2026-11-30T09:00:00Z")
    approved["record"]["evidence_id"] = "EV-APPROVED-02"
    approved["record"]["machine_id"] = "CNV-07"
    approved["record"]["root_cause"] = "Tension spring broke, so the belt slipped"
    approved["provenance"]["reviewer_supplied_fields"] = ["root_cause"]
    ks.put_verified(VerifiedEpisode.model_validate(approved), trace_id="TR-TEST-APPROVE")
    return ks


def test_badges_seeded_vs_reviewer_approved():
    assert knowledge.provenance_badge("synthetic-generator (not human-reviewed)") == {
        "badge": "seeded synthetic", "reviewer": None, "verified_by": "synthetic-generator (not human-reviewed)"}
    assert knowledge.provenance_badge("synthetic-fixture-author")["badge"] == "seeded synthetic"
    assert knowledge.provenance_badge("r1") == {"badge": "reviewer-approved", "reviewer": "r1", "verified_by": "r1"}
    assert knowledge.provenance_badge("")["badge"] == "seeded synthetic"


def test_new_approved_record_shows_reviewer_badge_with_its_reviewer(store):
    hits = knowledge.search(WORKER, "belt slipping", store=store)
    approved = next(h for h in hits if h["episode_id"] == "APPROVED-CONVEYOR-02")
    assert (approved["badge"], approved["reviewer"]) == ("reviewer-approved", "r1")
    seeded = next(h for h in hits if h["episode_id"] == "SYN-CONVEYOR-01")
    assert (seeded["badge"], seeded["reviewer"]) == ("seeded synthetic", None)
    assert all(h["similarity"] is not None for h in hits)


def test_symptom_query_ranks_matching_machine_first(store):
    hits = knowledge.search(WORKER, "overheating, high temperature", store=store)
    assert hits[0]["episode_id"] == "SYN-COMPRESSOR-01"


@pytest.mark.parametrize("filters,expected", [
    ({"machine": "Conveyor_Line "}, {"SYN-CONVEYOR-01", "APPROVED-CONVEYOR-02"}),
    ({"asset": "cnv-07"}, {"APPROVED-CONVEYOR-02"}),
    ({"verified_after": "2026-11-29T00:00:00Z"}, {"APPROVED-CONVEYOR-02"}),
    ({"verified_before": "2026-11-25T00:00:00+00:00"}, {"SYN-CONVEYOR-01", "SYN-COMPRESSOR-01"}),
    ({"text": "TENSION SPRING"}, {"APPROVED-CONVEYOR-02"}),
    ({"badge": "reviewer-approved"}, {"APPROVED-CONVEYOR-02"}),
    ({"badge": "seeded synthetic", "machine": "air_compressor"}, {"SYN-COMPRESSOR-01"}),
])
def test_filters_without_query(store, filters, expected):
    assert {h["episode_id"] for h in knowledge.search(WORKER, store=store, **filters)} == expected


def test_listing_without_query_is_newest_first_and_limited(store):
    hits = knowledge.search(REVIEWER, store=store)
    assert hits[0]["episode_id"] == "APPROVED-CONVEYOR-02" and hits[0]["similarity"] is None
    assert len(knowledge.search(REVIEWER, store=store, limit=1)) == 1


def test_by_machine_and_record_detail(store):
    assert [h["episode_id"] for h in knowledge.by_machine(ADMIN, "conveyor_line", store=store)] == [
        "APPROVED-CONVEYOR-02", "SYN-CONVEYOR-01"]
    detail = knowledge.record_detail(REVIEWER, "APPROVED-CONVEYOR-02", store=store)
    assert detail["badge"] == "reviewer-approved" and detail["reviewer"] == "r1"
    assert detail["provenance"]["reviewer_supplied_fields"] == ["root_cause"]
    assert detail["provenance"]["evidence_spans"] and detail["provenance"]["source_sha256"]
    assert detail["steps"] and detail["evidence_id"] == "EV-APPROVED-02"
    assert knowledge.record_detail(REVIEWER, "NO-SUCH-ID", store=store) is None


def test_every_role_can_view_but_anonymous_cannot(store):
    for who in (WORKER, REVIEWER, ADMIN):
        assert knowledge.search(who, store=store)
    for call in (lambda: knowledge.search(None, store=store),
                 lambda: knowledge.by_machine(None, "conveyor_line", store=store),
                 lambda: knowledge.record_detail(None, "SYN-CONVEYOR-01", store=store)):
        with pytest.raises(AuthorizationError):
            call()


@pytest.mark.parametrize("kwargs", [{"badge": "gold"}, {"limit": 0}])
def test_bad_arguments(store, kwargs):
    with pytest.raises(ValueError):
        knowledge.search(WORKER, store=store, **kwargs)


def test_default_store_is_opened_once(monkeypatch):
    import project.store.knowledge_store as ks_mod
    opened = []
    monkeypatch.setattr(ks_mod, "KnowledgeStore", lambda *a, **k: opened.append(1) or object())
    monkeypatch.setattr(knowledge, "_STORE", None)
    first = knowledge._default_store()
    assert knowledge._default_store() is first and len(opened) == 1


def test_record_approved_later_appears_on_the_same_store(store):
    assert not knowledge.search(WORKER, store=store, asset="CNV-99")
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))[0]
    raw.update(episode_id="LATER-01", verified_by="r1", verified_at="2026-12-01T09:00:00Z")
    raw["record"]["evidence_id"], raw["record"]["machine_id"] = "EV-LATER-01", "CNV-99"
    store.put_verified(VerifiedEpisode.model_validate(raw), trace_id="TR-TEST-LATER")
    hits = knowledge.search(WORKER, store=store, asset="CNV-99")
    assert [h["episode_id"] for h in hits] == ["LATER-01"] and hits[0]["reviewer"] == "r1"


def test_search_does_not_change_the_store(store):
    before = sorted(e.episode_id for e in store.snapshot(trace_id="TR-T")[0])
    knowledge.search(WORKER, "belt", store=store, text="belt")
    knowledge.record_detail(WORKER, "SYN-CONVEYOR-01", store=store)
    assert sorted(e.episode_id for e in store.snapshot(trace_id="TR-T")[0]) == before
