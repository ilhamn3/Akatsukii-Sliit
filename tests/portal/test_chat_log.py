"""Tests for project.portal.services.chat_log."""

from __future__ import annotations

from pathlib import Path
import pytest

from project.portal.auth import create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.rbac import AuthorizationError
from project.portal.services.chat_log import list_for_user, log_chat


def test_chat_log_roundtrip_isolation_and_permissions(tmp_path: Path):
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    try:
        ensure_schema(conn)
        w1 = create_user(conn, "w1", "pw-1", "Worker")
        w2 = create_user(conn, "w2", "pw-2", "Worker")
        rev = create_user(conn, "r1", "pw-3", "Reviewer")
        adm = create_user(conn, "a1", "pw-4", "Admin")

        row_id = log_chat(
            conn,
            w1,
            trace_id="TR-100",
            query="Spindle overheating",
            machine_id="cnc_lathe",
            asset_id="CNC-02",
            result={"diagnosed_cause": "clogged filter"},
        )
        assert row_id > 0
        log_chat(conn, w2, trace_id="TR-200", query="Press slow", machine_id="hydraulic_press", result={})

        w1_rows = list_for_user(conn, w1)
        assert len(w1_rows) == 1
        assert w1_rows[0]["trace_id"] == "TR-100"
        assert w1_rows[0]["asset_id"] == "CNC-02"
        assert w1_rows[0]["result"] == {"diagnosed_cause": "clogged filter"}

        # Reviewer, Admin, and None are denied chat:ask
        for unauthorized in (rev, adm, None):
            with pytest.raises(AuthorizationError):
                log_chat(conn, unauthorized, trace_id="TR-X", query="q")
            with pytest.raises(AuthorizationError):
                list_for_user(conn, unauthorized)
    finally:
        conn.close()
