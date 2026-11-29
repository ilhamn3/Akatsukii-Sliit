"""Headless AppTest tests for the reworked portal chat_page.py."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from project.portal.auth import create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.services import chat_log, feedback

CHAT_PATH = Path(__file__).resolve().parents[2] / "project" / "ui" / "chat_page.py"
ENTRY_PATH = Path(__file__).resolve().parents[2] / "project" / "ui" / "app.py"


def test_worker_chat_logs_row_saves_feedback_and_shows_provenance(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    portal_root = tmp_path / "portal-demo"
    portal_store = tmp_path / "portal-store"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(portal_store))
    monkeypatch.setenv("FACTORY_FAKE_LLM", "1")
    conn = get_portal_db(storage_root=portal_root)
    try:
        ensure_schema(conn)
        create_user(conn, "w_chat", "worker-pw1", "Worker")
    finally:
        conn.close()

    fake_result = {
        "final_answer": {
            "diagnosed_cause": "clogged chiller filter",
            "steps": [
                {"step_number": 1, "instruction": "[SAFETY CONTROL H02] Lock out power.", "evidence_ids": []},
                {"step_number": 2, "instruction": "Clean the chiller filter.", "evidence_ids": ["EV-EP-0001-S1"]},
            ],
            "safety_warnings": ["H02: Lock out and prove dead."],
            "failed_attempts_to_avoid": [],
            "hypotheses": [{"fault": "clogged chiller filter", "confidence": 0.88}],
            "abstained": False,
            "escalated": False,
        },
        "evidence": [
            {
                "evidence_id": "EV-EP-0001",
                "episode_id": "EP-0001",
                "snippet": "Cleaned chiller filter on lathe.",
                "similarity_score": 0.92,
                "verified_by": "synthetic-generator (not human-reviewed)",
                "outcome": "worked",
            }
        ],
        "trace_id": "TR-CHAT-001",
        "trace_events": [],
        "clarification_needed": False,
        "flags": {"fake_llm": True, "stub": False, "llm_check": "performed"},
        "error": None,
    }

    with patch("project.core.api._get_cached_graph", return_value=object()), \
         patch("project.core.api.run_query", return_value=fake_result) as mock_run:
        # Worker logs in via app.py -> lands on Worker Dashboard, then switches to Chat
        app = AppTest.from_file(str(ENTRY_PATH), default_timeout=30).run()
        app.text_input[0].set_value("w_chat")
        app.text_input[1].set_value("worker-pw1")
        app.button[0].click().run()
        assert not app.exception
        assert any("Worker Dashboard" in t.value for t in app.title)

        app.switch_page(str(CHAT_PATH)).run()
        assert not app.exception

        # Ask a question with optional asset ID
        app.sidebar.text_input[0].set_value("CNC-02")
        app.chat_input[0].set_value("Spindle running hot").run()
        assert not app.exception

        # Verify worker_id and machine_id were passed
        assert mock_run.call_args.kwargs["worker_id"] == "w_chat"
        assert mock_run.call_args.kwargs["machine_id"] == "CNC-02"

        # Verify safety notes appear above steps, confidence label, and seeded synthetic badge
        md_all = "\n".join(m.value for m in app.markdown)
        text_all = "\n".join(t.value for t in app.text)
        assert md_all.index("Safety Notes") < md_all.index("Recommended Steps")
        assert "model-estimated, uncalibrated" in md_all
        assert "seeded synthetic" in text_all

        # Click Helpful feedback button
        helpful_btn = [b for b in app.button if b.label == "Helpful"][0]
        helpful_btn.click().run()
        assert not app.exception

    # Verify chat_log row and answer_feedback row exist in portal.sqlite3
    conn = get_portal_db(storage_root=portal_root)
    try:
        worker = chat_log.list_for_user(
            conn,
            type("P", (), {"user_id": 1, "username": "w_chat", "role": "Worker"})(),
        )
        assert len(worker) == 1
        assert worker[0]["trace_id"] == "TR-CHAT-001"
        assert worker[0]["asset_id"] == "CNC-02"

        fb = feedback.list_for_trace(conn, "TR-CHAT-001")
        assert len(fb) == 1
        assert fb[0]["helpful"] == 1
    finally:
        conn.close()


@pytest.mark.parametrize("role", ["Reviewer", "Admin"])
def test_reviewer_and_admin_cannot_open_chat_page(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, role: str):
    from project.portal.auth import Principal

    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(tmp_path / "portal-demo"))
    app = AppTest.from_file(str(CHAT_PATH), default_timeout=30)
    app.session_state["principal"] = Principal(99, f"u_{role.lower()}", role)
    app.run()
    err_text = "\n".join(e.value for e in app.error)
    assert "does not have permission 'chat:ask'" in err_text
