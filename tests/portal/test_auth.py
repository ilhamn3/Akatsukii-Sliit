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

        # Deactivating an unlocked user works: wrong password gives generic AuthError, right password gives AccountInactiveError
        create_user(conn, "dave", "dave-pw", "Worker")
        deactivate_user(conn, "dave")
        with pytest.raises(AuthError, match="Invalid username or password.") as exc_info:
            login(conn, "dave", "wrong-pw")
        assert type(exc_info.value) is AuthError

        with pytest.raises(AccountInactiveError):
            login(conn, "dave", "dave-pw")
    finally:
        conn.close()


def test_expired_lock_resets_failed_attempts(tmp_path: Path):
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    try:
        ensure_schema(conn)
        create_user(conn, "carol", "carol-pw", "Worker")

        with pytest.raises(AuthError):
            login(conn, "carol", "bad-1", max_attempts=2, lockout_seconds=60)
        # Second failure locks the account with an already-expired timestamp
        with pytest.raises(AccountLockedError):
            login(conn, "carol", "bad-2", max_attempts=2, lockout_seconds=-1)

        # Next wrong attempt sees expired lock -> resets counter to 0 before counting -> AuthError (attempts=1), not immediate lock
        with pytest.raises(AuthError) as exc_info:
            login(conn, "carol", "bad-3", max_attempts=2, lockout_seconds=60)
        assert type(exc_info.value) is AuthError
        row = conn.execute("SELECT failed_attempts, locked_until FROM users WHERE username = 'carol'").fetchone()
        assert row["failed_attempts"] == 1
        assert row["locked_until"] is None
    finally:
        conn.close()
