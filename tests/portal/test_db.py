"""Tests for project.portal.db."""

from __future__ import annotations

import json
from pathlib import Path

from project.portal.auth import create_user
from project.portal.db import SCHEMA_VERSION, audit, ensure_schema, get_portal_db


def test_db_pragmas_schema_version_and_audit(tmp_path: Path):
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    try:
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        jm = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        bt = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
        assert fk == 1
        assert str(jm).lower() == "wal"
        assert bt >= 5000

        ensure_schema(conn)
        # Idempotent second call
        ensure_schema(conn)

        ver = conn.execute("SELECT version FROM schema_version").fetchone()[0]
        assert ver == SCHEMA_VERSION

        principal = create_user(conn, "worker1", "pass-123", "Worker")
        audit(conn, principal, "test_action", "target:1", {"k": "v"})

        rows = conn.execute(
            "SELECT user_id, username, role, action, target, details_json FROM portal_audit ORDER BY id"
        ).fetchall()
        assert len(rows) >= 2
        last = rows[-1]
        assert last["user_id"] == principal.user_id
        assert last["username"] == "worker1"
        assert last["role"] == "Worker"
        assert last["action"] == "test_action"
        assert last["target"] == "target:1"
        assert json.loads(last["details_json"]) == {"k": "v"}
    finally:
        conn.close()
