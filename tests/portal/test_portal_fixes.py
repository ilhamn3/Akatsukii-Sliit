"""Regression tests for the portal fixes found in the 29 Nov review of portal/main."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from project.portal.auth import Principal, create_user, refresh_principal
from project.portal.db import ensure_schema, get_portal_db
from project.portal.services import admin_stats, chat_log, issues, monitoring, users
from project.portal.storage import DEFAULT_KNOWLEDGE_STORE, StorageGuardError, validate_knowledge_storage_root

UI = Path(__file__).resolve().parents[2] / "project" / "ui"
ENTRY = UI / "app.py"
CHAT = UI / "chat_page.py"
TRACE_VIEWER = UI / "pages" / "2_Trace_Viewer.py"


@pytest.fixture
def conn():
    c = get_portal_db()
    ensure_schema(c)
    yield c
    c.close()


def _event(tid, agent, decision, output=None, **extra):
    # Shape written by TraceLogger.log: digests, scalars stored as strings.
    return {"ts": "2026-11-29T10:00:00+00:00", "trace_id": tid, "session_id": "SES-1", "agent": agent,
            "stub": False, "event": "AGENT_COMPLETED", "input_digest": {"query": "q"},
            "output_digest": output, "decision": decision, "latency_ms": 100.0, "error": None,
            "llm": "gemini:gemini-3.5-flash-lite", **extra}


# ----------------------------------------------------------------- monitoring

def test_monitoring_reads_output_digests_and_string_booleans(tmp_path):
    log = tmp_path / "trace.jsonl"
    rows = [
        _event("TR-AAAA0001", "OrchestratorFinalize", "ESCALATED", {"escalated": "True", "abstained": "False"}),
        _event("TR-AAAA0002", "SafetyAgent", "SAFETY_APPROVE", {"llm_check": "skipped_timeout"}),
        _event("TR-AAAA0003", "OrchestratorFinalize", "FINALIZED", {"abstained": "False", "escalated": "False"}),
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monitoring.clear_monitoring_cache()
    stats = monitoring.get_monitoring_stats(Principal(1, "a", "Admin"), log_path=log)
    assert stats["total_runs"] == 3
    assert stats["escalated_count"] == 1       # was always 0: only `output_data` was read
    assert stats["degraded_count"] == 1        # same
    assert stats["abstained_count"] == 0       # "False" must not count as true


def test_monitoring_counts_only_portal_chat_runs_when_given_the_chat_log(tmp_path, conn):
    worker = create_user(conn, "w1", "pw-w1", "Worker")
    chat_log.log_chat(conn, worker, trace_id="TR-UI000001", query="q", result={})
    log = tmp_path / "trace.jsonl"
    rows = [_event("TR-UI000001", "SafetyAgent", "SAFETY_VETO"),
            _event("TR-DE000001", "SafetyAgent", "SAFETY_APPROVE")]   # a dev-eval run, same ID shape
    log.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monitoring.clear_monitoring_cache()
    ids = monitoring.portal_trace_ids(conn)
    assert ids == {"TR-UI000001"}
    stats = monitoring.get_monitoring_stats(Principal(1, "a", "Admin"), log_path=log, ui_trace_ids=ids)
    assert stats["total_runs"] == 1 and stats["vetoed_count"] == 1


# ----------------------------------------------------------------- storage guard

def test_knowledge_root_guard(monkeypatch, tmp_path):
    monkeypatch.delenv("FACTORY_MEMORY_STORAGE", raising=False)
    with pytest.raises(StorageGuardError, match="not set"):
        validate_knowledge_storage_root()
    for bad in (tmp_path / ".local-data", DEFAULT_KNOWLEDGE_STORE):   # benchmark layout; repo default
        monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(bad))
        with pytest.raises(StorageGuardError):
            validate_knowledge_storage_root()
    monkeypatch.setenv("FACTORY_MEMORY_BENCHMARK_STORE", str(tmp_path / "bench"))
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(tmp_path / "bench"))
    with pytest.raises(StorageGuardError):
        validate_knowledge_storage_root()
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(tmp_path / ".local-data" / "portal-store"))
    assert validate_knowledge_storage_root().name == "portal-store"


def test_app_refuses_to_start_on_the_benchmark_knowledge_store(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(tmp_path / ".local-data"))
    app = AppTest.from_file(str(ENTRY), default_timeout=30).run()
    assert any("benchmark store" in e.value for e in app.error)
    assert not app.text_input  # No sign-in form.


# ----------------------------------------------------------------- live account checks

def test_deactivation_and_role_change_apply_to_an_open_session(conn):
    admin = create_user(conn, "a1", "pw-admin-1", "Admin")
    w = create_user(conn, "w1", "pw-worker-1", "Worker")
    users.assign_role(conn, admin, username="w1", role="Reviewer")
    assert refresh_principal(conn, w) == Principal(w.user_id, "w1", "Reviewer")
    users.deactivate_user(conn, admin, username="w1")
    assert refresh_principal(conn, w) is None

    app = AppTest.from_file(str(ENTRY), default_timeout=30)
    app.session_state["principal"] = w
    app.run()
    assert any("no longer active" in x.value for x in app.warning)
    assert "principal" not in app.session_state
    assert [t.label for t in app.text_input] == ["Username", "Password"]


def test_reset_password_needs_eight_characters(conn):
    admin = create_user(conn, "a1", "pw-admin-1", "Admin")
    create_user(conn, "w1", "pw-worker-1", "Worker")
    with pytest.raises(ValueError, match="at least 8"):
        users.reset_password(conn, admin, username="w1", new_password="short")


# ----------------------------------------------------------------- chat page

RESULT = {
    "final_answer": {
        "diagnosed_cause": "clogged chiller filter",
        "steps": [{"step_number": 1, "instruction": "Clean the chiller filter.", "evidence_ids": ["EV-1"]}],
        "safety_warnings": [], "failed_attempts_to_avoid": [], "abstained": False, "escalated": False,
        "alternative_hypotheses": [{"rank": 1, "fault": "Spindle bearing lubrication failure", "confidence": 0.85}],
    },
    "evidence": [{"evidence_id": "EV-1", "episode_id": "EP-1", "snippet": "s", "similarity_score": 0.9,
                  "verified_by": "unknown", "outcome": "unknown"}],
    "trace_id": "TR-CHATFIX1", "trace_events": [], "clarification_needed": False,
    "flags": {"fake_llm": True, "stub": False, "llm_check": "performed"}, "error": None,
}


def test_chat_shows_hypotheses_honest_badge_and_reports_with_kind_and_own_text(conn):
    worker = create_user(conn, "w1", "pw-worker-1", "Worker")
    with patch("project.core.api._get_cached_graph", return_value=object()), \
         patch("project.core.api.run_query", return_value=RESULT):
        app = AppTest.from_file(str(CHAT), default_timeout=30)
        app.session_state["principal"] = worker
        app.run()
        app.chat_input[0].set_value("Spindle running hot").run()
        assert not app.exception
        md = "\n".join(m.value for m in app.markdown)
        assert "Spindle bearing lubrication failure" in md and "uncalibrated" in md
        assert any("provenance unknown" in t.value for t in app.text)
        assert not any("reviewer-approved" in t.value for t in app.text)

        prefix = "fb_1_TR-CHATFIX1"
        assert app.button(key=f"{prefix}_report").disabled  # Needs the Worker's own words.
        app.radio(key=f"{prefix}_report_kind").set_value("unsafe")
        app.text_area(key=f"{prefix}_report_text").input("Step skips lockout").run()
        app.button(key=f"{prefix}_report").click().run()
    [report] = issues.my_reports(conn, worker)
    assert (report["kind"], report["text"]) == ("unsafe", "Step skips lockout")


# ----------------------------------------------------------------- trace viewer and settings

def test_trace_viewer_shows_digests(monkeypatch, tmp_path, conn):
    log = tmp_path / "trace.jsonl"
    log.write_text(json.dumps(_event("TR-PORTAL-SUB-1", "ExtractionAgent", "EXTRACTION_DRAFT_CREATED",
                                     {"decision": "EXTRACTION_DRAFT_CREATED"})), encoding="utf-8")
    monkeypatch.setattr("project.core.trace.DEFAULT_LOG_PATH", log)
    app = AppTest.from_file(str(TRACE_VIEWER), default_timeout=30)
    app.session_state["principal"] = Principal(1, "a1", "Admin")
    app.run()
    assert any(m.value == "**Output (digest):**" for m in app.markdown)
    app.selectbox[1].select("UI runs only").run()   # TR-PORTAL-... counts as a portal run
    assert app.selectbox[2].options == ["TR-PORTAL-SUB-1"]


def test_settings_report_the_model_from_the_environment(monkeypatch):
    admin = Principal(1, "a1", "Admin")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    info = admin_stats.get_settings_info(admin)
    assert info["model_name"] == "gemini:gemini-3.5-flash-lite"
    assert info["thresholds"]["abstention_similarity_threshold"] == 0.55
    assert "not-a-real-key" not in json.dumps(info)
    monkeypatch.delenv("GEMINI_MODEL")
    assert "not set" in admin_stats.get_settings_info(admin)["model_name"]


# ----------------------------------------------------------------- dashboards (requirements gaps)

def test_reviewer_dashboard_shows_real_queue_numbers_and_my_claims(monkeypatch, tmp_path, conn):
    from project.portal.services import review, submissions
    from project.store.knowledge_store import KnowledgeStore
    from project.store.review_queue import ReviewQueue
    from tests.validation_helpers import HashEmbedder

    store = KnowledgeStore(tmp_path / "k" / "store" / "repairs.sqlite3", embedder=HashEmbedder())
    queue = ReviewQueue(tmp_path / "k" / "review" / "q.sqlite3", store=store)
    monkeypatch.setattr(review, "_default_pipeline", lambda: (queue, store))
    worker = create_user(conn, "w1", "pw-worker-1", "Worker")
    reviewer = create_user(conn, "r1", "pw-review-1", "Reviewer")
    form = {"machine_type": "air_compressor", "symptoms": ["compressor trips on overload"],
            "root_cause": "blocked intake filter", "steps": ["Isolate the compressor", "Replace the intake filter"]}
    first = submissions.submit(conn, worker, form, queue=queue, store=store)
    second = submissions.submit(conn, worker, {**form, "root_cause": "seized cooling fan"}, queue=queue, store=store)
    review.claim(conn, reviewer, first["queue_item_id"], queue=queue)
    review.reject(conn, reviewer, first["queue_item_id"], "Duplicate of an existing record", queue=queue)
    review.claim(conn, reviewer, second["queue_item_id"], queue=queue)

    app = AppTest.from_file(str(UI / "pages" / "15_Reviewer_Dashboard.py"), default_timeout=30)
    app.session_state["principal"] = reviewer
    app.run()
    assert not app.exception
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Pending reviews"] == "1" and metrics["Claimed by me"] == "1"
    assert metrics["Decisions by me"] == "1" and metrics["Rejected (all reviewers)"] == "1"
    claims_table, recent_table = app.dataframe[0].value, app.dataframe[1].value
    assert list(claims_table["item"]) == [second["queue_item_id"]]
    assert list(recent_table["note / reason"]) == ["Duplicate of an existing record"]


def test_admin_dashboard_shows_agent_and_safety_headlines(monkeypatch, tmp_path, conn):
    admin = create_user(conn, "a1", "pw-admin-1", "Admin")
    worker = create_user(conn, "w1", "pw-worker-1", "Worker")
    chat_log.log_chat(conn, worker, trace_id="TR-UI000002", query="q", result={})
    log = tmp_path / "trace.jsonl"
    log.write_text(json.dumps(_event("TR-UI000002", "SafetyAgent", "SAFETY_VETO")), encoding="utf-8")
    monkeypatch.setattr("project.core.trace.DEFAULT_LOG_PATH", log)
    monkeypatch.setattr("project.portal.services.monitoring.DEFAULT_LOG_PATH", log)
    monitoring.clear_monitoring_cache()
    app = AppTest.from_file(str(UI / "pages" / "3_Admin_Dashboard.py"), default_timeout=30)
    app.session_state["principal"] = admin
    app.run()
    assert not app.exception
    metrics = {m.label: m.value for m in app.metric}
    assert metrics["Real chat runs"] == "1" and metrics["Safety veto / refusal"] == "1"
