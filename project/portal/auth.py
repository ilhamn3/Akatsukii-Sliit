"""Demo-grade portal authentication (scrypt passwords, three fixed roles, lockout)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
import sqlite3
from typing import Optional

from project.portal.db import audit

VALID_ROLES = ("Worker", "Reviewer", "Admin")
DEFAULT_MAX_FAILED_ATTEMPTS = 5
DEFAULT_LOCKOUT_SECONDS = 300


@dataclass(frozen=True)
class Principal:
    """Authenticated portal user identity."""

    user_id: int
    username: str
    role: str


class AuthError(Exception):
    """Base authentication failure."""


class AccountLockedError(AuthError):
    """Raised when an account is temporarily locked after repeated failures."""


class AccountInactiveError(AuthError):
    """Raised when an inactive account attempts to log in."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the `users` table (one role per user, CHECK on the three roles)."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('Worker', 'Reviewer', 'Admin')),
            is_active INTEGER NOT NULL DEFAULT 1,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            created_at TEXT NOT NULL
        )
        """
    )


def hash_password(password: str) -> str:
    """Hash a password with scrypt and a random 16-byte salt."""
    if not password:
        raise ValueError("Password must not be empty.")
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored `scrypt$salt$digest` string."""
    try:
        scheme, salt_hex, digest_hex = stored_hash.split("$", 2)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    salt = bytes.fromhex(salt_hex)
    expected = bytes.fromhex(digest_hex)
    actual = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=len(expected),
    )
    return hmac.compare_digest(actual, expected)


def create_user(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    role: str,
    *,
    actor: Optional[Principal] = None,
) -> Principal:
    """Create a new portal user with one of the three fixed roles."""
    clean_name = username.strip()
    if not clean_name:
        raise ValueError("Username must not be empty.")
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'. Expected one of {VALID_ROLES}.")

    pw_hash = hash_password(password)
    now_iso = _utc_now().isoformat()
    cur = conn.execute(
        """
        INSERT INTO users (username, password_hash, role, is_active, failed_attempts, locked_until, created_at)
        VALUES (?, ?, ?, 1, 0, NULL, ?)
        """,
        (clean_name, pw_hash, role, now_iso),
    )
    conn.commit()
    created = Principal(user_id=int(cur.lastrowid), username=clean_name, role=role)
    audit(conn, actor or created, "create_user", f"user:{clean_name}", {"role": role})
    return created


def login(
    conn: sqlite3.Connection,
    username: str,
    password: str,
    *,
    max_attempts: int = DEFAULT_MAX_FAILED_ATTEMPTS,
    lockout_seconds: int = DEFAULT_LOCKOUT_SECONDS,
) -> Principal:
    """Authenticate `username` + `password`, enforcing lockout and active checks."""
    clean_name = username.strip()
    row = conn.execute(
        "SELECT id, username, password_hash, role, is_active, failed_attempts, locked_until "
        "FROM users WHERE username = ?",
        (clean_name,),
    ).fetchone()
    if row is None:
        raise AuthError("Invalid username or password.")

    now = _utc_now()
    current_attempts = int(row["failed_attempts"])
    locked_until = row["locked_until"]
    if locked_until:
        lock_dt = datetime.fromisoformat(locked_until)
        if lock_dt > now:
            raise AccountLockedError("Account is temporarily locked due to failed login attempts.")
        # Lock expired: reset counter before evaluating the next attempt.
        current_attempts = 0
        conn.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = ?",
            (row["id"],),
        )
        conn.commit()

    if not verify_password(password, row["password_hash"]):
        attempts = current_attempts + 1
        new_locked_until: Optional[str] = None
        if attempts >= max_attempts:
            new_locked_until = (now + timedelta(seconds=lockout_seconds)).isoformat()
        conn.execute(
            "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
            (attempts, new_locked_until, row["id"]),
        )
        conn.commit()
        if new_locked_until is not None:
            raise AccountLockedError("Account locked after too many failed login attempts.")
        raise AuthError("Invalid username or password.")

    if not row["is_active"]:
        raise AccountInactiveError("Account is deactivated.")

    conn.execute(
        "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = ?",
        (row["id"],),
    )
    conn.commit()
    principal = Principal(user_id=int(row["id"]), username=row["username"], role=row["role"])
    audit(conn, principal, "login", f"user:{principal.username}")
    return principal


def refresh_principal(conn: sqlite3.Connection, principal: Principal) -> Optional[Principal]:
    """The session's account as it is now: None if deleted or deactivated, else its current role.

    The portal calls this on every run, so a deactivation or role change takes effect in an
    open session instead of at the next sign-in.
    """
    row = conn.execute(
        "SELECT id, username, role, is_active FROM users WHERE id = ?", (principal.user_id,)
    ).fetchone()
    if row is None or not row["is_active"] or row["username"] != principal.username:
        return None
    return Principal(user_id=int(row["id"]), username=row["username"], role=row["role"])


def deactivate_user(
    conn: sqlite3.Connection,
    username: str,
    *,
    actor: Optional[Principal] = None,
) -> None:
    """Deactivate a user account, refusing to deactivate the last active Admin."""
    row = conn.execute(
        "SELECT id, username, role, is_active FROM users WHERE username = ?",
        (username.strip(),),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown user: {username}")

    if row["role"] == "Admin" and row["is_active"]:
        admin_count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'Admin' AND is_active = 1"
        ).fetchone()[0]
        if admin_count <= 1:
            raise ValueError("Cannot deactivate the last active Admin.")

    conn.execute("UPDATE users SET is_active = 0 WHERE id = ?", (row["id"],))
    conn.commit()
    audit(conn, actor, "deactivate_user", f"user:{row['username']}")


def seed_admin_from_env(conn: sqlite3.Connection) -> Optional[Principal]:
    """Create an initial Admin from `PORTAL_ADMIN_USER`/`PORTAL_ADMIN_PASSWORD` if no Admin exists."""
    existing = conn.execute("SELECT 1 FROM users WHERE role = 'Admin' LIMIT 1").fetchone()
    if existing is not None:
        return None
    username = os.getenv("PORTAL_ADMIN_USER", "").strip()
    password = os.getenv("PORTAL_ADMIN_PASSWORD", "")
    if not username or not password:
        return None
    return create_user(conn, username, password, "Admin")


if __name__ == "__main__":
    from project.portal.db import ensure_schema as db_ensure_schema, get_portal_db

    conn = get_portal_db()
    db_ensure_schema(conn)
    admin_user = os.getenv("PORTAL_ADMIN_USER", "admin").strip() or "admin"
    admin_pass = os.getenv("PORTAL_ADMIN_PASSWORD") or secrets.token_urlsafe(16)
    principal = create_user(conn, admin_user, admin_pass, "Admin")
    print(f"Created Admin '{principal.username}' (id={principal.user_id}).")
    if not os.getenv("PORTAL_ADMIN_PASSWORD"):
        print(f"Generated one-time password: {admin_pass}")
