"""Vertical slice, end to end, with the portal's real defaults (no injected queue or store).

Worker submits repair text -> A2 extraction & A3 validation -> Review Queue ->
Reviewer claims, corrects & approves -> Worker asks a question and the answer cites the new
record -> Admin opens that run in the Trace Viewer.

Offline: FakeLLM (canned form extraction for A2, the built-in fake for Pipeline B) and the
test-only bag-of-words embedder instead of MiniLM (no model download). Storage is the temp
portal and knowledge roots from tests/portal_env.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from project.core import api as core_api
from project.core import trace as core_trace
from project.portal.auth import create_user, login
from project.portal.db import ensure_schema, get_portal_db
from project.portal.services import chat_log, knowledge, review, submissions
from tests.validation_helpers import HashEmbedder

TRACE_VIEWER = Path(__file__).resolve().parents[2] / "project" / "ui" / "pages" / "2_Trace_Viewer.py"
FORM = {
    "machine_type": "conveyor_line",
    "asset_id": "CNV-02",
    "symptoms": ["return belt squeals at start-up", "belt edge frayed on the drive side"],
    "root_cause": "seized return idler bearing",
    "steps": ["Lock out and tag out the conveyor drive", "Replace the seized return idler",
              "Run the belt empty and listen for the squeal"],
    "safety_precautions": ["Lock out the drive before touching the belt"],
    "outcome": "belt ran quietly for a full shift",
}


@pytest.fixture
def slice_env(monkeypatch, isolated_portal_env):
    monkeypatch.setenv("FACTORY_FAKE_LLM", "1")
    embedder = HashEmbedder()
    monkeypatch.setattr("project.store.knowledge_store.get_cached_embedder", lambda **_: embedder)
    monkeypatch.setattr(review, "_PIPELINE", {})
    monkeypatch.setattr(knowledge, "_STORE", None)
    # RetrievalNode keeps one HybridRetriever per process, bound to whatever store was the default
    # when an earlier test built it; start this run on the temp store.
    monkeypatch.setattr("project.core.stubs.retrieval_node._RETRIEVER_CACHE", {})
    core_api.clear_api_caches()
    # The Trace Viewer reads the default log path; point it at this test's trace file.
    monkeypatch.setattr(core_trace, "DEFAULT_LOG_PATH", core_trace.TraceLogger.get_instance().log_path)
    yield
    core_api.clear_api_caches()


def test_vertical_slice_end_to_end(slice_env):
    conn = get_portal_db()
    ensure_schema(conn)
    create_user(conn, "worker1", "pw-worker-1", "Worker")
    create_user(conn, "reviewer1", "pw-reviewer-1", "Reviewer")
    create_user(conn, "admin1", "pw-admin-1", "Admin")
    worker = login(conn, "worker1", "pw-worker-1")
    reviewer = login(conn, "reviewer1", "pw-reviewer-1")
    admin = login(conn, "admin1", "pw-admin-1")

    # 1-2. Worker submits; A2 and A3 run and queue it.
    sub = submissions.submit(conn, worker, FORM)
    assert sub["status"] == "pending_review", sub

    # 3. Reviewer claims, corrects and approves (through the unchanged ReviewQueue.approve).
    review.claim(conn, reviewer, sub["queue_item_id"])
    detail = review.item_detail(conn, reviewer, sub["queue_item_id"])
    corrections = review.corrections_from_edits(detail["item"], {
        **detail["fields"], "root_cause": "seized return idler bearing (no grease since install)"})
    episode = review.approve_with_corrections(conn, reviewer, sub["queue_item_id"], corrections)
    assert submissions.status_of(conn, sub["id"]) == "approved"
    evidence_id = episode["record"]["evidence_id"]

    # 4. Worker asks; Pipeline B retrieves and cites the new record.
    result = core_api.run_query("return belt squeals at start-up and the belt edge is frayed",
                                machine_type="conveyor_line", worker_id=worker.username)
    assert result["error"] is None, result["error"]
    cited = {ev["evidence_id"] for ev in result["evidence"]}
    assert evidence_id in cited, result["evidence"]
    hit = next(ev for ev in result["evidence"] if ev["evidence_id"] == evidence_id)
    assert hit["verified_by"] == "reviewer1"
    chat_log.log_chat(conn, worker, trace_id=result["trace_id"], query="return belt squeals",
                      machine_id="conveyor_line", result=result)

    # 5. Admin opens that run in the Trace Viewer ("UI runs only" = runs in the chat log).
    app = AppTest.from_file(str(TRACE_VIEWER), default_timeout=30)
    app.session_state["principal"] = admin
    app.run()
    app.selectbox[1].select("UI runs only").run()
    assert result["trace_id"] in app.selectbox[2].options
    app.selectbox[2].select(result["trace_id"]).run()
    assert not app.exception
    agents = set(app.dataframe[0].value["agent"])
    assert {"DiagnosticAgent", "RetrievalNode", "SafetyAgent"} <= agents
    conn.close()
