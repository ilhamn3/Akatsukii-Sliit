"""Read-only Worker Dashboard service."""

from __future__ import annotations

from collections import Counter
import importlib
import sqlite3
from typing import Any, Dict, List, Optional

from project.portal.auth import Principal
from project.portal.rbac import require
from project.portal.services import chat_log


def worker_dashboard(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
) -> Dict[str, Any]:
    """Assemble Worker Dashboard data from real portal tables/services."""
    require(principal, "chat:ask")
    assert principal is not None

    recent_chats = chat_log.list_for_user(conn, principal, limit=10)

    # Submissions status counts (lazy import until Kavibarath's submissions service lands)
    submissions_info: Dict[str, Any]
    try:
        sub_mod = importlib.import_module("project.portal.services.submissions")
        my_subs_fn = getattr(sub_mod, "my_submissions", None)
        if not callable(my_subs_fn):
            raise AttributeError("my_submissions not available")
        try:
            items = my_subs_fn(conn, principal)
        except TypeError:
            items = my_subs_fn(principal)
        counts = dict(Counter(str(it.get("status") or "unknown") for it in (items or [])))
        submissions_info = {"status": "ok", "counts": counts, "total": sum(counts.values())}
    except (ModuleNotFoundError, AttributeError):
        submissions_info = {
            "status": "unavailable",
            "message": "available after the submissions service lands",
            "counts": {},
            "total": 0,
        }

    # Open issue reports (lazy import)
    reports_info: Dict[str, Any]
    try:
        issues_mod = importlib.import_module("project.portal.services.issues")
        my_reports_fn = getattr(issues_mod, "my_reports", None)
        if not callable(my_reports_fn):
            raise AttributeError("my_reports not available")
        all_reports: List[Dict[str, Any]] = my_reports_fn(conn, principal, limit=100)
        open_reports = [r for r in all_reports if str(r.get("status") or "open") == "open"]
        reports_info = {"status": "ok", "open_reports": open_reports, "open_count": len(open_reports)}
    except (ModuleNotFoundError, AttributeError):
        reports_info = {
            "status": "unavailable",
            "message": "available after the issues service lands",
            "open_reports": [],
            "open_count": 0,
        }

    quick_actions = [
        "Ask Troubleshooting Assistant (Chat)",
        "Search Knowledge Base",
        "My Issue Reports",
        "View Portal Roadmap",
    ]

    return {
        "recent_chats": recent_chats,
        "submissions": submissions_info,
        "reports": reports_info,
        "quick_actions": quick_actions,
    }
