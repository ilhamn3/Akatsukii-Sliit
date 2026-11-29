"""Tests for project.portal.services.users."""

from __future__ import annotations

from pathlib import Path
import pytest

from project.portal.auth import AccountInactiveError, create_user as auth_create_user, login
from project.portal.db import ensure_schema, get_portal_db
from project.portal.rbac import AuthorizationError
from project.portal.services import users


def test_users_service_crud_audit_and_last_admin_guard(tmp_path: Path):
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    try:
        ensure_schema(conn)
        admin = auth_create_user(conn, "admin1", "admin-pw-1", "Admin")
        with pytest.raises(ValueError, match="at least 8 characters"):
            users.create_user(conn, admin, username="short", password="short", role="Worker")
        worker = users.create_user(conn, admin, username="w1", password="worker-pw1", role="Worker")

        listed = users.list_users(conn, admin)
        assert [u["username"] for u in listed] == ["admin1", "w1"]
        assert all("password_hash" not in u for u in listed)

        # Promote w1 to Reviewer
        users.assign_role(conn, admin, username="w1", role="Reviewer")
        assert login(conn, "w1", "worker-pw1").role == "Reviewer"

        # Deactivate & reactivate
        users.deactivate_user(conn, admin, username="w1")
        with pytest.raises(AccountInactiveError):
            login(conn, "w1", "worker-pw1")
        users.activate_user(conn, admin, username="w1")
        assert login(conn, "w1", "worker-pw1").username == "w1"

        # Reset password
        users.reset_password(conn, admin, username="w1", new_password="new-pw-1234")
        assert login(conn, "w1", "new-pw-1234").username == "w1"

        # Last active Admin cannot be demoted or deactivated
        with pytest.raises(ValueError, match="last active Admin"):
            users.assign_role(conn, admin, username="admin1", role="Worker")
        with pytest.raises(ValueError, match="last active Admin"):
            users.deactivate_user(conn, admin, username="admin1")

        # Audit entries written
        actions = [
            r["action"]
            for r in conn.execute("SELECT action FROM portal_audit ORDER BY id").fetchall()
        ]
        for expected in ("create_user", "assign_role", "deactivate_user", "activate_user", "reset_password"):
            assert expected in actions

        # Non-admins are denied
        reviewer = login(conn, "w1", "new-pw-1234")
        for unauthorized in (worker, reviewer, None):
            with pytest.raises(AuthorizationError):
                users.list_users(conn, unauthorized)
            with pytest.raises(AuthorizationError):
                users.create_user(conn, unauthorized, username="x", password="p", role="Worker")
            with pytest.raises(AuthorizationError):
                users.assign_role(conn, unauthorized, username="w1", role="Worker")
            with pytest.raises(AuthorizationError):
                users.deactivate_user(conn, unauthorized, username="w1")
            with pytest.raises(AuthorizationError):
                users.activate_user(conn, unauthorized, username="w1")
            with pytest.raises(AuthorizationError):
                users.reset_password(conn, unauthorized, username="w1", new_password="p2")
    finally:
        conn.close()
