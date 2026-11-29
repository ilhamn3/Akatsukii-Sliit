"""Tests for project.portal.auth."""

from __future__ import annotations

from pathlib import Path
import pytest

from project.portal.auth import (
    AccountInactiveError,
    AccountLockedError,
    AuthError,
    Principal,
    create_user,
    deactivate_user,
    login,
)
from project.portal.db import ensure_schema, get_portal_db


def test_create_user_scrypt_and_login(tmp_path: Path):
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    try:
        ensure_schema(conn)
        created = create_user(conn, "alice", "s3cr3t-pw", "Worker")
        assert isinstance(created, Principal)
        assert created.username == "alice"
        assert created.role == "Worker"

        stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (created.user_id,)).fetchone()[0]
        assert stored.startswith("scrypt$")
        assert "s3cr3t-pw" not in stored

        logged_in = login(conn, "alice", "s3cr3t-pw")
        assert logged_in == created
    finally:
        conn.close()


def test_lockout_and_last_admin_protection(tmp_path: Path):
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    try:
        ensure_schema(conn)
        create_user(conn, "bob", "good-pw", "Reviewer")
        create_user(conn, "rootadmin", "admin-pw", "Admin")

        with pytest.raises(AuthError):
            login(conn, "bob", "wrong", max_attempts=2)
        with pytest.raises(AccountLockedError):
            login(conn, "bob", "wrong", max_attempts=2, lockout_seconds=60)
        # Even right password is blocked while locked
        with pytest.raises(AccountLockedError):
            login(conn, "bob", "good-pw", max_attempts=2, lockout_seconds=60)

        # Last active Admin cannot be deactivated
        with pytest.raises(ValueError, match="last active Admin"):
            deactivate_user(conn, "rootadmin")

        # Deactivating a Reviewer works and blocks login
        deactivate_user(conn, "bob")
        with pytest.raises(AccountInactiveError):
            login(conn, "bob", "good-pw")
    finally:
        conn.close()
