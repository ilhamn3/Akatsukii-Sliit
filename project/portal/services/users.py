"""Admin user management service (requires `admin:users`, audits all changes)."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from project.portal.auth import (
    VALID_ROLES,
    Principal,
    create_user as auth_create_user,
    deactivate_user as auth_deactivate_user,
    hash_password,
)
from project.portal.db import audit
from project.portal.rbac import require


def list_users(conn: sqlite3.Connection, principal: Optional[Principal]) -> List[Dict[str, Any]]:
    """List all portal accounts (without password hashes), enforcing `admin:users`."""
    require(principal, "admin:users")
    rows = conn.execute(
        """
        SELECT id, username, role, is_active, failed_attempts, locked_until, created_at
        FROM users
        ORDER BY id ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def create_user(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    username: str,
    password: str,
    role: str,
) -> Principal:
    """Create a user account as Admin, enforcing `admin:users` and auditing."""
    require(principal, "admin:users")
    if len(password or "") < 8:
        raise ValueError("Password must be at least 8 characters long.")
    return auth_create_user(conn, username, password, role, actor=principal)


def assign_role(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    username: str,
    role: str,
) -> None:
    """Assign one of the three fixed roles to `username`; refuses demoting the last active Admin."""
    require(principal, "admin:users")
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'. Expected one of {VALID_ROLES}.")

    row = conn.execute(
        "SELECT id, username, role, is_active FROM users WHERE username = ?",
        (username.strip(),),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown user: {username}")

    old_role = row["role"]
    if old_role == "Admin" and row["is_active"] and role != "Admin":
        admin_count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'Admin' AND is_active = 1"
        ).fetchone()[0]
        if admin_count <= 1:
            raise ValueError("Cannot demote the last active Admin.")

    conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, row["id"]))
    conn.commit()
    audit(
        conn,
        principal,
        "assign_role",
        f"user:{row['username']}",
        {"old_role": old_role, "new_role": role},
    )


def deactivate_user(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    username: str,
) -> None:
    """Deactivate a user account, refusing to deactivate the last active Admin."""
    require(principal, "admin:users")
    auth_deactivate_user(conn, username, actor=principal)


def activate_user(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    username: str,
) -> None:
    """Re-activate a user account and clear any lockout counters."""
    require(principal, "admin:users")
    row = conn.execute(
        "SELECT id, username FROM users WHERE username = ?",
        (username.strip(),),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown user: {username}")

    conn.execute(
        "UPDATE users SET is_active = 1, failed_attempts = 0, locked_until = NULL WHERE id = ?",
        (row["id"],),
    )
    conn.commit()
    audit(conn, principal, "activate_user", f"user:{row['username']}")


def reset_password(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    username: str,
    new_password: str,
) -> None:
    """Reset a user's password and clear lockout counters, auditing the reset."""
    require(principal, "admin:users")
    if len(new_password or "") < 8:  # Same rule as create_user.
        raise ValueError("Password must be at least 8 characters long.")
    row = conn.execute(
        "SELECT id, username FROM users WHERE username = ?",
        (username.strip(),),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown user: {username}")

    pw_hash = hash_password(new_password)
    conn.execute(
        "UPDATE users SET password_hash = ?, failed_attempts = 0, locked_until = NULL WHERE id = ?",
        (pw_hash, row["id"]),
    )
    conn.commit()
    audit(conn, principal, "reset_password", f"user:{row['username']}")
