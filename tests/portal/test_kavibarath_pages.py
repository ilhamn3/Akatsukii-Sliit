"""Headless AppTest tests for Submit Knowledge, My Submissions and Review History.

Real services, real ReviewQueue/KnowledgeStore in temp storage, fake LLM (canned form extraction).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from project.core.trace import TraceLogger
from project.portal.auth import Principal, create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.services import review, submissions
from project.store.knowledge_store import KnowledgeStore
from project.store.review_queue import ReviewQueue
from tests.validation_helpers import HashEmbedder

PAGES = Path(__file__).resolve().parents[2] / "project" / "ui" / "pages"
SUBMIT = PAGES / "13_Submit_Knowledge.py"
MINE = PAGES / "14_My_Submissions.py"
HISTORY = PAGES / "12_Review_History.py"
FORM = {"machine_type": "conveyor_line", "symptoms": ["belt drifts to one side"],
        "root_cause": "misaligned tail pulley", "steps": ["Lock out the conveyor", "Square the tail pulley"],
        "safety_precautions": ["Lock out the drive before touching the belt"]}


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
             "a1": create_user(conn, "a1", "pw-a1", "Admin")}
    yield conn, users, queue, store
    conn.close()


def run(page, principal, **state):
    app = AppTest.from_file(str(page), default_timeout=30)
    app.session_state["principal"] = principal
    for key, value in state.items():
        app.session_state[key] = value
    return app.run()


def widget(items, label_start):
    return next(w for w in items if w.label.startswith(label_start))


@pytest.mark.parametrize("page,allowed,denied", [(SUBMIT, "w1", "r1"), (MINE, "w1", "a1"), (HISTORY, "r1", "w1")])
def test_role_access(portal, page, allowed, denied):
    _, users, _, _ = portal
    ok = run(page, users[allowed])
    assert not ok.exception and not any("does not have permission" in e.value for e in ok.error)
    no = run(page, users[denied])
    assert any("does not have permission" in e.value for e in no.error)
    unauth = AppTest.from_file(str(page), default_timeout=30).run()
    assert any("Authentication required" in e.value for e in unauth.error)


def test_worker_submits_the_form_and_it_reaches_the_queue(portal):
    conn, users, queue, _ = portal
    app = run(SUBMIT, users["w1"])
    assert any("FAKE LLM ACTIVE" in w.value for w in app.warning)
    widget(app.selectbox, "Machine type").select("conveyor_line")
    widget(app.text_area, "Symptoms").input("belt drifts to one side")
    widget(app.text_input, "Root cause").input("misaligned tail pulley")
    widget(app.text_area, "Repair steps").input("Lock out the conveyor\nSquare the tail pulley")
    widget(app.text_area, "Safety precautions").input("Lock out the drive before touching the belt")
    widget(app.button, "Send for review").click().run()
    assert not app.exception
    assert any("waiting for a reviewer" in s.value for s in app.success)
    [item] = queue.list_items(status="pending")
    assert [s.value for s in item.draft.extraction.steps] == ["Lock out the conveyor", "Square the tail pulley"]
    [mine] = submissions.my_submissions(conn, users["w1"], queue=queue)
    assert mine["status"] == "pending" and mine["queue_item_id"] == item.item_id


def test_chat_handoff_prefills_but_never_submits(portal):
    _, users, queue, _ = portal
    prefill = {"machine_type": "cnc_lathe", "asset_id": "CNC-02", "query": "spindle alarm after the fix",
               "trace_id": "TR-CHAT-1"}
    app = run(SUBMIT, users["w1"], prefill_submission=prefill)
    assert widget(app.selectbox, "Machine type").value == "cnc_lathe"
    assert widget(app.text_input, "Asset").value == "CNC-02"
    assert widget(app.text_area, "Symptoms").value == "spindle alarm after the fix"
    assert any("TR-CHAT-1" in t.value for t in app.text)
    assert queue.list_items(status=None) == []  # Nothing queued until the Worker presses Send.
    widget(app.text_input, "Root cause").input("worn spindle bearing")
    widget(app.text_area, "Repair steps").input("Replace the spindle bearing")
    widget(app.button, "Send for review").click().run()
    [item] = queue.list_items(status="pending")
    assert "prefill_submission" not in app.session_state


def test_my_submissions_shows_feedback_once_and_offers_resubmit(portal):
    conn, users, queue, store = portal
    sub = submissions.submit(conn, users["w1"], FORM, queue=queue, store=store)
    review.claim(conn, users["r1"], sub["queue_item_id"], queue=queue)
    review.reject(conn, users["r1"], sub["queue_item_id"], "Add the belt tension check **now**", queue=queue)

    app = run(MINE, users["w1"])
    assert any("1 new decision" in s.value for s in app.success)
    assert any(t.value == "Add the belt tension check **now**" for t in app.text)  # Plain text, not markdown.
    assert not any("belt tension" in m.value for m in app.markdown)
    app.button(key=f"resubmit_{sub['id']}").click().run()
    assert app.session_state["resubmit_from"] == sub["id"]
    again = run(MINE, users["w1"])
    assert not any("new decision" in s.value for s in again.success)  # Seen now.

    form_page = run(SUBMIT, users["w1"], resubmit_from=sub["id"])
    assert any("Resubmitting submission" in i.value for i in form_page.info)
    assert widget(form_page.text_input, "Root cause").value == "misaligned tail pulley"
    widget(form_page.text_area, "Repair steps").input("Lock out the conveyor\nSquare the tail pulley\nCheck belt tension")
    widget(form_page.button, "Send for review").click().run()
    statuses = sorted(s["status"] for s in submissions.my_submissions(conn, users["w1"], queue=queue))
    assert statuses == ["pending", "resubmitted"]


def test_review_history_lists_decisions_with_corrections(portal):
    conn, users, queue, store = portal
    sub = submissions.submit(conn, users["w1"], FORM, queue=queue, store=store)
    review.claim(conn, users["r1"], sub["queue_item_id"], queue=queue)
    review.approve_with_corrections(conn, users["r1"], sub["queue_item_id"], {"root_cause": "pulley out of square"},
                                    queue=queue, store=store)
    app = run(HISTORY, users["r1"])
    assert not app.exception
    rows = app.dataframe[0].value
    approved = rows[rows["action"] == "APPROVED"].iloc[0]
    assert approved["reviewer"] == "r1" and "corrected: root_cause" in approved["details"]
    assert set(rows["action"]) >= {"ENQUEUED", "CLAIMED", "APPROVED", "CLAIM_CLOSED"}
    app.selectbox(key="rh_action").select("REJECTED").run()
    assert any("No review events match" in i.value for i in app.info)


def test_admin_workload_page_gets_a_list(portal):
    conn, users, queue, store = portal
    sub = submissions.submit(conn, users["w1"], FORM, queue=queue, store=store)
    review.claim(conn, users["r1"], sub["queue_item_id"], queue=queue)
    assert review.workload(conn) == [{"reviewer": "r1", "open_claims": 1, "completed_decisions": 0}]
    assert review.workload(conn, Principal(users["a1"].user_id, "a1", "Admin"))[0]["open_claims"] == 1
