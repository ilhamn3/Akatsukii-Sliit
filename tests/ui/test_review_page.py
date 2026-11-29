"""Review Queue page against a REAL ReviewQueue and KnowledgeStore (no mocked services).

Only the review service's default pipeline is redirected to temporary storage with the
test-only embedder; the page, the portal services, ReviewQueue, A3 and A4 all run for real.
The reviewer is the signed-in account; a decision needs a claim.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from project.agents.a3_validation import validate_draft
from project.core.trace import TraceLogger
from project.portal.auth import Principal, create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.services import review, submissions
from project.store.knowledge_store import KnowledgeStore
from project.store.review_queue import ReviewQueue
from tests.validation_helpers import SHA_B, HashEmbedder, make_draft

# AppTest's 3 s default is too tight on a cold first run (pages import the store and graph).
APP_TIMEOUT_S = 30
REVIEW_PATH = Path(__file__).resolve().parents[2] / "project" / "ui" / "pages" / "1_Review_Queue.py"


@pytest.fixture
def portal(tmp_path, monkeypatch):
    monkeypatch.delenv("FACTORY_MEMORY_STORAGE", raising=False)
    monkeypatch.setenv("FACTORY_FAKE_LLM", "1")
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(tmp_path / "portal-demo"))
    monkeypatch.setattr(TraceLogger, "_instance", TraceLogger(str(tmp_path / "trace.jsonl")))
    store = KnowledgeStore(tmp_path / "knowledge" / "store" / "repairs.sqlite3", embedder=HashEmbedder())
    queue = ReviewQueue(tmp_path / "knowledge" / "review" / "queue.sqlite3", store=store)
    monkeypatch.setattr(review, "_default_pipeline", lambda: (queue, store))
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    ensure_schema(conn)
    users = {"w1": create_user(conn, "w1", "pw-w1", "Worker"), "r1": create_user(conn, "r1", "pw-r1", "Reviewer"),
             "r2": create_user(conn, "r2", "pw-r2", "Reviewer"), "a1": create_user(conn, "a1", "pw-a1", "Admin")}
    yield conn, users, queue, store
    conn.close()


def enqueue(queue, store, tmp_path, **kwargs):
    draft = make_draft(tmp_path, **kwargs)
    return queue.enqueue(draft, validate_draft(draft, trace_id="TR-UI", queue=queue, store=store), trace_id="TR-UI")


def open_page(principal, item_id=None):
    app = AppTest.from_file(str(REVIEW_PATH), default_timeout=APP_TIMEOUT_S)
    app.session_state["principal"] = principal
    app.run()
    if item_id is not None:
        app.selectbox(key="rq_selected").select(item_id).run()
    return app


def page_text(app) -> str:
    parts = [m.value for m in app.markdown] + [e.value for e in app.error] + [w.value for w in app.warning]
    return "\n".join(parts + [t.value for t in app.text])


@pytest.mark.parametrize("who", ["w1", "a1"])
def test_workers_and_admins_cannot_open_the_review_queue(portal, who):
    _, users, _, _ = portal
    app = open_page(users[who])
    assert any("does not have permission 'review:view'" in e.value for e in app.error)
    assert not app.dataframe


def test_reviewer_sees_every_fact_claims_then_approves_as_their_account(portal, tmp_path):
    _, users, queue, store = portal
    item = enqueue(queue, store, tmp_path, complete=True)
    app = open_page(users["r1"], item.item_id)
    assert not app.exception
    text = page_text(app)
    for shown in ("Replacing the sensor", "the connector, not the sensor, was at fault",  # Failed attempt.
                  "**Tools**", "**Parts**", "(none extracted)", "loose connector", "stored energy"):
        assert shown in text, shown
    assert "Fixture output, not a model run" in "\n".join(e.value for e in app.error)
    assert "offline_fixture_output" in text and "uncalibrated" in text
    assert all(t.key != "reviewer_name" for t in app.text_input)  # No free-text name box any more.

    assert not [b for b in app.button if b.key == f"approve_{item.item_id}"]  # Claim first.
    app.button(key=f"claim_{item.item_id}").click().run()
    assert any("You claimed" in s.value for s in app.success)
    approve = app.button(key=f"approve_{item.item_id}")
    assert approve.disabled  # Confirmation not ticked yet.
    app.checkbox(key=f"confirm_{item.item_id}").check().run()
    app.button(key=f"approve_{item.item_id}").click().run()
    assert not app.exception
    episode = store.get(item.episode_id, trace_id="TR-READ")
    assert episode.verified_by == "r1"
    assert queue.get(item.item_id).status == "approved"


def test_blocked_draft_is_approvable_only_after_the_reviewer_corrects_its_fields(portal, tmp_path):
    _, users, queue, store = portal
    item = enqueue(queue, store, tmp_path, sha=SHA_B)  # root_cause and why_failed unknown: blocking.
    app = open_page(users["r1"], item.item_id)
    app.button(key=f"claim_{item.item_id}").click().run()
    app.checkbox(key=f"confirm_{item.item_id}").check().run()
    assert app.button(key=f"approve_{item.item_id}").disabled  # Blocking fields still blank.

    app.text_input(key=f"edit_{item.item_id}_root_cause").input("loose connector").run()
    assert app.button(key=f"approve_{item.item_id}").disabled  # One correction is not enough.
    app.text_input(key=f"edit_{item.item_id}_failed_attempts.0.why_failed").input("the sensor was fine").run()
    assert not app.button(key=f"approve_{item.item_id}").disabled
    app.button(key=f"approve_{item.item_id}").click().run()
    assert not app.exception and not app.error
    episode = store.get(item.episode_id, trace_id="TR-READ")
    assert episode.record.root_cause == "loose connector"
    assert episode.provenance.reviewer_supplied_fields == ["failed_attempts.0.why_failed", "root_cause"]


def test_duplicate_source_can_only_be_rejected_with_a_reason(portal, tmp_path):
    _, users, queue, store = portal
    first = enqueue(queue, store, tmp_path, complete=True)
    dup = enqueue(queue, store, tmp_path, complete=True)  # Same recording: duplicate_source blocks.
    assert dup.item_id != first.item_id
    app = open_page(users["r1"], dup.item_id)
    app.button(key=f"claim_{dup.item_id}").click().run()
    assert "It can only be rejected" in "\n".join(e.value for e in app.error)
    app.checkbox(key=f"confirm_{dup.item_id}").check().run()
    assert app.button(key=f"approve_{dup.item_id}").disabled
    assert app.button(key=f"reject_{dup.item_id}").disabled  # No reason yet.
    app.text_area(key=f"reason_{dup.item_id}").input("same recording as an earlier item").run()
    app.button(key=f"reject_{dup.item_id}").click().run()
    assert queue.get(dup.item_id).status == "rejected"
    assert queue.get(dup.item_id).decided_by == "r1"


def test_another_reviewers_claim_blocks_actions_and_own_submissions_cannot_be_reviewed(portal):
    conn, users, queue, store = portal
    form = {"machine_type": "cnc_lathe", "symptoms": ["spindle hot"], "root_cause": "clogged chiller filter",
            "steps": ["Clean the chiller filter"], "safety_precautions": ["Lock out the lathe"]}
    sub = submissions.submit(conn, users["w1"], form, queue=queue, store=store)
    review.claim(conn, users["r2"], sub["queue_item_id"], queue=queue)
    app = open_page(users["r1"], sub["queue_item_id"])
    assert "Claimed by r2" in page_text(app)
    assert not [b for b in app.button if b.key in (f"approve_{sub['queue_item_id']}", f"claim_{sub['queue_item_id']}")]
    assert "Submitted by w1" in page_text(app)

    review.release(conn, users["r2"], sub["queue_item_id"])
    conn.execute("UPDATE users SET role = 'Reviewer' WHERE id = ?", (users["w1"].user_id,))
    conn.commit()
    app = open_page(Principal(users["w1"].user_id, "w1", "Reviewer"), sub["queue_item_id"])
    assert any("your own submission" in w.value for w in app.warning)
    assert not [b for b in app.button if b.key == f"claim_{sub['queue_item_id']}"]


def test_user_written_text_is_not_rendered_as_markdown(portal):
    conn, users, queue, store = portal
    nasty = "**bold** <b>html</b> [link](http://x)"
    sub = submissions.submit(conn, users["w1"], {"machine_type": "cnc_lathe", "symptoms": ["spindle hot"],
                                                 "root_cause": f"filter {nasty}", "steps": ["Clean it"]},
                             queue=queue, store=store)
    app = open_page(users["r1"], sub["queue_item_id"])
    assert any(nasty in t.value for t in app.text)
    assert not any(nasty in m.value for m in app.markdown)
