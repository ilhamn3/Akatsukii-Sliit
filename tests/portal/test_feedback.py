"""Tests for project.portal.services.feedback."""

from __future__ import annotations

from pathlib import Path
import pytest

from project.portal.auth import create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.rbac import AuthorizationError
from project.portal.services.chat_log import log_chat
from project.portal.services.feedback import list_for_trace, submit_feedback


def test_feedback_submission_validation_and_permissions(tmp_path: Path):
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    try:
        ensure_schema(conn)
        worker = create_user(conn, "w1", "pw-1", "Worker")
        other_worker = create_user(conn, "w2", "pw-1b", "Worker")
        reviewer = create_user(conn, "r1", "pw-2", "Reviewer")
        admin = create_user(conn, "a1", "pw-3", "Admin")

        log_chat(conn, worker, trace_id="TR-101", query="Spindle hot", machine_id="cnc_lathe", result={})

        # Unknown trace_id or trace belonging to another user -> ValueError
        with pytest.raises(ValueError, match="Unknown trace_id"):
            submit_feedback(conn, worker, trace_id="TR-MISSING", helpful=True)
        with pytest.raises(ValueError, match="Unknown trace_id"):
            submit_feedback(conn, other_worker, trace_id="TR-101", helpful=True)

        fb_id = submit_feedback(
            conn,
            worker,
            trace_id="TR-101",
            helpful=True,
            repair_outcome="worked",
            note="Filter clean fixed it",
        )
        assert fb_id > 0

        rows = list_for_trace(conn, "TR-101")
        assert len(rows) == 1
        assert rows[0]["helpful"] == 1
        assert rows[0]["repair_outcome"] == "worked"
        assert rows[0]["note"] == "Filter clean fixed it"

        with pytest.raises(ValueError, match="Invalid repair_outcome"):
            submit_feedback(conn, worker, trace_id="TR-101", repair_outcome="unknown")

        with pytest.raises(ValueError, match="Provide helpful"):
            submit_feedback(conn, worker, trace_id="TR-101")

        for unauthorized in (reviewer, admin, None):
            with pytest.raises(AuthorizationError):
                submit_feedback(conn, unauthorized, trace_id="TR-101", helpful=False)
    finally:
        conn.close()
