"""SQLite connection, schema bootstrapping, and portal audit helper (`portal.sqlite3`)."""

from __future__ import annotations

from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Callable, Iterable, Optional

from project.portal.storage import portal_db_path

SCHEMA_VERSION = 1

_SERVICE_MODULES = (
    "project.portal.auth",
    "project.portal.services.chat_log",
    "project.portal.services.feedback",
    "project.portal.services.submissions",
    "project.portal.services.review",
    "project.portal.services.issues",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_portal_db(
    db_path: Optional[Path | str] = None,
    *,
    storage_root: Optional[Path | str] = None,
) -> sqlite3.Connection:
    """Open a connection to `portal.sqlite3` with FK, WAL, and busy_timeout configured."""
    target = Path(db_path) if db_path is not None else portal_db_path(storage_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def ensure_schema(
    conn: sqlite3.Connection,
    *,
    extra_migrators: Optional[Iterable[Callable[[sqlite3.Connection], None]]] = None,
) -> None:
    """Create core portal tables and run `ensure_schema(conn)` on all registered modules."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
        """
    )

    for mod_name in _SERVICE_MODULES:
        try:
            mod = importlib.import_module(mod_name)
        except ModuleNotFoundError:
            continue
        fn = getattr(mod, "ensure_schema", None)
        if callable(fn):
            fn(conn)

    if extra_migrators:
        for fn in extra_migrators:
            fn(conn)

    # portal_audit references users(id), so ensure users exists first via auth.ensure_schema
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS portal_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id),
            username TEXT NOT NULL,
            role TEXT NOT NULL,
            action TEXT NOT NULL,
            target TEXT NOT NULL,
            details_json TEXT,
            created_at TEXT NOT NULL
        )
        """
    )

    existing = conn.execute(
        "SELECT 1 FROM schema_version WHERE version = ?",
        (SCHEMA_VERSION,),
    ).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
            (SCHEMA_VERSION, _utc_now_iso()),
        )
    conn.commit()


def audit(
    conn: sqlite3.Connection,
    principal: Any,
    action: str,
    target: str,
    details: Optional[dict[str, Any]] = None,
) -> None:
    """Record a portal action in `portal_audit`."""
    user_id = getattr(principal, "user_id", None) if principal is not None else None
    username = getattr(principal, "username", "system") if principal is not None else "system"
    role = getattr(principal, "role", "system") if principal is not None else "system"
    details_json = json.dumps(details, sort_keys=True) if details is not None else None
    conn.execute(
        """
        INSERT INTO portal_audit (user_id, username, role, action, target, details_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, username, role, action, target, details_json, _utc_now_iso()),
    )
    conn.commit()
