"""Submissions and review services against a REAL ReviewQueue and KnowledgeStore (temp files).

A2, A3 and A4 run for real; only the LLM is the offline FakeLLM with the canned form
extraction (FACTORY_FAKE_LLM=1), and the embedder is the test-only bag-of-words one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from project.core.llm import FakeLLM
from project.core.trace import TraceLogger
from project.core.validation_schemas import ReviewBlocked
from project.portal.auth import Principal, create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.rbac import AuthorizationError
from project.portal.services import knowledge, review, submissions
from project.portal.storage import DEFAULT_BENCHMARK_STORE, DEFAULT_KNOWLEDGE_STORE, StorageGuardError
from project.store.knowledge_store import KnowledgeStore
from project.store.review_queue import ReviewQueue
from tests.validation_helpers import HashEmbedder

FORM = {
    "machine_type": "cnc_lathe",
    "asset_id": "LATHE-03",
    "symptoms": ["spindle housing too hot to touch", "thermal alarm ALM-410 after two hours"],
    "root_cause": "clogged filter in the spindle chiller",
    "steps": ["Lock out and tag out the lathe", "Remove and clean the chiller filter",
              "Run the spindle and check the housing temperature"],
    "tools": ["filter wrench"],
    "safety_precautions": ["Isolate electrical power before opening the chiller"],
    "failed_attempts": [{"action": "Replaced the thermal sensor", "outcome": "alarm returned",
                         "why_failed": "the sensor was not at fault"}],
    "outcome": "spindle ran cool for a full shift",
}


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FACTORY_FAKE_LLM", "1")
    # Activation points FACTORY_MEMORY_STORAGE at the benchmark root, which also holds pytest's
    # temp dirs on this layout; the portal guard (rightly) refuses anything inside it.
    monkeypatch.delenv("FACTORY_MEMORY_STORAGE", raising=False)
    monkeypatch.setattr(TraceLogger, "_instance", TraceLogger(str(tmp_path / "trace.jsonl")))
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    ensure_schema(conn)
    store = KnowledgeStore(tmp_path / "knowledge" / "store" / "repairs.sqlite3", embedder=HashEmbedder())
    queue = ReviewQueue(tmp_path / "knowledge" / "review" / "review_queue.sqlite3", store=store)
    users = {
        "w1": create_user(conn, "w1", "pw-w1", "Worker"),
        "w2": create_user(conn, "w2", "pw-w2", "Worker"),
        "r1": create_user(conn, "r1", "pw-r1", "Reviewer"),
        "r2": create_user(conn, "r2", "pw-r2", "Reviewer"),
        "a1": create_user(conn, "a1", "pw-a1", "Admin"),
    }
    yield conn, users, queue, store
    conn.close()


def _submit(env, who="w1", form=FORM, **kw):
    conn, users, queue, store = env
    return submissions.submit(conn, users[who], form, queue=queue, store=store, **kw)


def test_worker_submission_reaches_the_queue_as_pending(env):
    conn, users, queue, _ = env
    sub = _submit(env)
    assert sub["extraction_status"] == "extracted" and sub["queue_item_id"]
    assert submissions.status_of(conn, sub["id"], queue=queue) == "pending_review"
    item = queue.get(sub["queue_item_id"])
    assert item.status == "pending"
    assert "offline_fixture_output" in item.draft.review_reasons
    [mine] = submissions.my_submissions(conn, users["w1"], queue=queue)
    assert mine["status"] == "pending" and mine["queue_item_id"] == sub["queue_item_id"]
    listed = review.list_queue(conn, users["r1"], queue=queue)
    assert [r["item_id"] for r in listed] == [sub["queue_item_id"]]
    assert listed[0]["submitted_by"] == "w1"


def test_duplicate_submission_is_refused_but_another_worker_gets_their_own_item(env):
    first = _submit(env)
    with pytest.raises(ValueError, match="already submitted"):
        _submit(env)
    other = _submit(env, who="w2")
    assert other["queue_item_id"] != first["queue_item_id"]


def test_permissions_are_checked_in_the_services(env):
    conn, users, queue, store = env
    sub = _submit(env)
    item = sub["queue_item_id"]
    with pytest.raises(AuthorizationError):
        submissions.submit(conn, users["r1"], FORM, queue=queue, store=store)  # Reviewers don't submit.
    with pytest.raises(AuthorizationError):
        submissions.submit(conn, users["a1"], FORM, queue=queue, store=store)
    for who in ("w1", "a1"):
        with pytest.raises(AuthorizationError):
            review.claim(conn, users[who], item, queue=queue)
        with pytest.raises(AuthorizationError):
            review.list_queue(conn, users[who], queue=queue)
        with pytest.raises(AuthorizationError):
            review.approve_with_corrections(conn, users[who], item, {}, queue=queue, store=store)
    with pytest.raises(AuthorizationError):
        submissions.my_submissions(conn, users["r1"], queue=queue)
    with pytest.raises(AuthorizationError):
        review.claim(conn, None, item, queue=queue)


def test_claims_are_exclusive_and_show_as_under_review(env):
    conn, users, queue, store = env
    sub = _submit(env)
    item = sub["queue_item_id"]
    with pytest.raises(ValueError, match="Claim review item"):
        review.approve_with_corrections(conn, users["r1"], item, {}, queue=queue, store=store)
    review.claim(conn, users["r1"], item, queue=queue)
    review.claim(conn, users["r1"], item, queue=queue)  # Idempotent for the holder.
    with pytest.raises(ValueError, match="already claimed by r1"):
        review.claim(conn, users["r2"], item, queue=queue)
    with pytest.raises(AuthorizationError, match="claimed by r1"):
        review.reject(conn, users["r2"], item, "not accurate", queue=queue)
    assert submissions.my_submissions(conn, users["w1"], queue=queue)[0]["status"] == "under_review"
    assert review.list_queue(conn, users["r2"], claimed="others", queue=queue)[0]["claimed_by"] == "r1"
    assert review.list_queue(conn, users["r2"], claimed="unclaimed", queue=queue) == []
    with pytest.raises(ValueError, match="do not hold"):
        review.release(conn, users["r2"], item)
    review.release(conn, users["r1"], item)
    review.claim(conn, users["r2"], item, queue=queue)
    assert review.workload(conn, queue=queue) == [
        {"reviewer": "r1", "open_claims": 0, "completed_decisions": 0},
        {"reviewer": "r2", "open_claims": 1, "completed_decisions": 0},
    ]


def test_a_reviewer_cannot_claim_or_approve_their_own_submission(env):
    conn, users, queue, store = env
    sub = _submit(env)
    # w1 later becomes a Reviewer (Admin role change); the submission is still theirs.
    conn.execute("UPDATE users SET role = 'Reviewer' WHERE id = ?", (users["w1"].user_id,))
    conn.commit()
    promoted = Principal(users["w1"].user_id, "w1", "Reviewer")
    with pytest.raises(AuthorizationError, match="own submission"):
        review.claim(conn, promoted, sub["queue_item_id"], queue=queue)
    with pytest.raises(AuthorizationError, match="own submission"):
        review.approve_with_corrections(conn, promoted, sub["queue_item_id"], {}, queue=queue, store=store)
    detail = review.item_detail(conn, promoted, sub["queue_item_id"], queue=queue)
    assert detail["is_own"] is True
    assert queue.get(sub["queue_item_id"]).status == "pending"


def test_corrected_approval_is_published_retrievable_and_keeps_the_original_draft(env):
    conn, users, queue, store = env
    sub = _submit(env)
    item_id = sub["queue_item_id"]
    review.claim(conn, users["r1"], item_id, queue=queue)
    detail = review.item_detail(conn, users["r1"], item_id, queue=queue)
    edits = {**detail["fields"], "root_cause": "blocked chiller filter and low coolant"}
    corrections = review.corrections_from_edits(detail["item"], edits)
    assert corrections == {"root_cause": "blocked chiller filter and low coolant"}
    assert review.unresolved_blocking(detail["item"], corrections) == []

    episode = review.approve_with_corrections(conn, users["r1"], item_id, corrections, note="checked on site",
                                              queue=queue, store=store)
    assert episode["verified_by"] == "r1"
    assert episode["record"]["root_cause"] == "blocked chiller filter and low coolant"
    assert episode["provenance"]["reviewer_supplied_fields"] == ["root_cause"]
    stored_item = queue.get(item_id)
    assert stored_item.status == "approved"
    assert stored_item.draft.extraction.root_cause.value == "clogged filter in the spindle chiller"  # Original kept.
    assert review.open_claims(conn) == {}
    assert submissions.status_of(conn, sub["id"], queue=queue) == "approved"

    # Retrievable by the search the chat and Knowledge Search use, with the corrected value.
    hits = knowledge.search(users["w2"], "spindle housing too hot", store=store)
    assert hits[0]["episode_id"] == episode["episode_id"]
    assert hits[0]["root_cause"] == "blocked chiller filter and low coolant"
    assert hits[0]["badge"] == knowledge.APPROVED

    [mine] = submissions.my_submissions(conn, users["w1"], queue=queue)
    assert mine["status"] == "approved" and mine["corrected_fields"] == ["root_cause"]
    assert mine["reviewer_feedback"] == "checked on site" and mine["unseen"] is True
    submissions.mark_seen(conn, users["w1"])
    assert submissions.unseen_decisions(conn, users["w1"], queue=queue) == []

    actions = [e["action"] for e in review.history(conn, users["r2"], item_id=item_id, queue=queue)]
    assert actions[0] == "CLAIM_CLOSED" or actions[0] == "APPROVED"
    assert {"ENQUEUED", "CLAIMED", "APPROVED", "CLAIM_CLOSED"} <= set(actions)
    dash = review.dashboard(conn, users["r1"], queue=queue)
    assert dash["approved"] == 1 and dash["completed_by_me"] == 1 and dash["median_decision_seconds"] is not None
    assert review.workload(conn, queue=queue)[0] == {"reviewer": "r1", "open_claims": 0, "completed_decisions": 1}


def test_blocked_draft_needs_its_fields_filled_before_approval(env):
    conn, users, queue, store = env
    form = {k: v for k, v in FORM.items() if k not in ("root_cause",)}
    sub = _submit(env, form=form)
    item_id = sub["queue_item_id"]
    review.claim(conn, users["r1"], item_id, queue=queue)
    detail = review.item_detail(conn, users["r1"], item_id, queue=queue)
    assert "root_cause" in detail["targets"]
    unchanged = review.corrections_from_edits(detail["item"], detail["fields"])
    assert review.unresolved_blocking(detail["item"], unchanged)
    with pytest.raises(ReviewBlocked):
        review.approve_with_corrections(conn, users["r1"], item_id, unchanged, queue=queue, store=store)
    assert queue.get(item_id).status == "pending"
    assert review.open_claims(conn)[item_id]["reviewer"] == "r1"  # Still claimed after a refusal.
    fixed = review.corrections_from_edits(detail["item"], {**detail["fields"], "root_cause": "clogged chiller filter"})
    assert review.unresolved_blocking(detail["item"], fixed) == []
    episode = review.approve_with_corrections(conn, users["r1"], item_id, fixed, queue=queue, store=store)
    assert episode["record"]["root_cause"] == "clogged chiller filter"


def test_rejection_needs_a_reason_and_can_be_resubmitted_once(env):
    conn, users, queue, store = env
    sub = _submit(env)
    item_id = sub["queue_item_id"]
    review.claim(conn, users["r1"], item_id, queue=queue)
    with pytest.raises(ValueError, match="reason"):
        review.reject(conn, users["r1"], item_id, " ", queue=queue)
    review.reject(conn, users["r1"], item_id, "Steps skip the bleed-down check", queue=queue)
    assert queue.get(item_id).status == "rejected"
    assert store.get(queue.get(item_id).episode_id, trace_id="TR-T") is None  # Never published.
    [mine] = submissions.my_submissions(conn, users["w1"], queue=queue)
    assert mine["status"] == "rejected" and mine["reviewer_feedback"] == "Steps skip the bleed-down check"

    with pytest.raises(AuthorizationError):
        submissions.resubmit(conn, users["w2"], sub["id"], FORM, queue=queue, store=store)
    new = submissions.resubmit(conn, users["w1"], sub["id"], {**FORM, "steps": FORM["steps"] + ["Bleed down"]},
                               queue=queue, store=store)
    assert new["status"] == "pending_review"
    statuses = {s["id"]: s["status"] for s in submissions.my_submissions(conn, users["w1"], queue=queue)}
    assert statuses == {sub["id"]: "resubmitted", new["id"]: "pending"}
    with pytest.raises(ValueError, match="already resubmitted"):
        submissions.resubmit(conn, users["w1"], sub["id"], FORM, queue=queue, store=store)
    detail = review.item_detail(conn, users["r2"], new["queue_item_id"], queue=queue)
    assert detail["previous_submission"]["status"] == "rejected"
    assert detail["previous_submission"]["decision_note"] == "Steps skip the bleed-down check"


def test_failed_extraction_is_kept_with_its_reason(env):
    conn, users, queue, store = env
    sub = _submit(env, llm_client=FakeLLM(should_fail=True))
    assert sub["status"] == "extraction_failed" and sub["queue_item_id"] is None
    assert "Simulated LLM" in sub["extraction_error"]
    assert queue.list_items(status=None) == []
    again = _submit(env)  # A failed attempt does not block a retry.
    assert again["status"] == "pending_review"


def test_portal_refuses_the_benchmark_and_default_stores(tmp_path, monkeypatch):
    for blocked in (DEFAULT_BENCHMARK_STORE / "repairs.sqlite3", DEFAULT_KNOWLEDGE_STORE / "store" / "repairs.sqlite3",
                    tmp_path / ".local-data" / "store" / "repairs.sqlite3"):
        with pytest.raises(StorageGuardError):
            review.assert_writable(blocked, tmp_path / "q.sqlite3")
    monkeypatch.setenv("FACTORY_MEMORY_BENCHMARK_STORE", str(tmp_path / "bench"))
    with pytest.raises(StorageGuardError):
        review.assert_writable(tmp_path / "bench" / "store" / "repairs.sqlite3", tmp_path / "q.sqlite3")
    review.assert_writable(tmp_path / "portal-knowledge" / "store" / "repairs.sqlite3",
                           tmp_path / "portal-knowledge" / "review" / "q.sqlite3")
    # Default pipeline resolves FACTORY_MEMORY_STORAGE; pointing it at a .local-data root is refused.
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(tmp_path / ".local-data"))
    monkeypatch.setattr(review, "_PIPELINE", {})
    with pytest.raises(StorageGuardError):
        review.pipeline()


def test_workload_survives_an_unavailable_queue(env, monkeypatch):
    conn, users, _, _ = env

    def refuse(*_a, **_k):
        raise StorageGuardError("refused")

    monkeypatch.setattr(review, "pipeline", refuse)
    assert review.workload(conn) == [{"reviewer": "r1", "open_claims": 0, "completed_decisions": None},
                                     {"reviewer": "r2", "open_claims": 0, "completed_decisions": None}]
    with pytest.raises(AuthorizationError):
        review.workload(conn, users["w1"])
