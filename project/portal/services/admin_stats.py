"""Read-only Admin dashboard, audit-log, settings, and consistency-check services."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

import yaml

from project.portal.auth import Principal
from project.portal.db import SCHEMA_VERSION
from project.portal.rbac import require
from project.portal.storage import get_portal_storage_root

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ALIASES_PATH = ROOT / "project" / "data" / "entities" / "aliases.yaml"
DEFAULT_CONFIG_PATH = ROOT / "project" / "core" / "config.yaml"


def _classify_provenance(verified_by: Optional[str]) -> str:
    vb = str(verified_by or "").strip()
    if vb.startswith("synthetic-generator"):
        return "seeded"
    if vb and vb.lower() not in {"unknown", "none"}:
        return "reviewer-approved"
    return "unclassified"


def get_admin_dashboard(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    store_db_path: Optional[Path] = None,
    queue_db_path: Optional[Path] = None,
    aliases_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return read-only Admin Dashboard cards, isolating store/queue failures per card."""
    require(principal, "admin:dashboard")

    # 1. Users by role
    role_rows = conn.execute(
        "SELECT role, COUNT(*) AS cnt FROM users GROUP BY role"
    ).fetchall()
    users_by_role = {"Worker": 0, "Reviewer": 0, "Admin": 0}
    for r in role_rows:
        users_by_role[str(r["role"])] = int(r["cnt"])
    users_by_role["total"] = sum(users_by_role.values())

    # 2. Machines from aliases.yaml (+ distinct assets from store below)
    machines_card: Dict[str, Any] = {"status": "ok", "machine_types": [], "assets": []}
    try:
        ap = aliases_path or DEFAULT_ALIASES_PATH
        raw_aliases = yaml.safe_load(ap.read_text(encoding="utf-8")) or {}
        m_map = raw_aliases.get("machine_types") or raw_aliases
        if isinstance(m_map, dict):
            machines_card["machine_types"] = sorted(str(k) for k in m_map.keys())
    except Exception as exc:
        machines_card = {"status": "unavailable", "error": str(exc), "machine_types": [], "assets": []}

    # 3. Knowledge split (seeded vs reviewer-approved) + distinct assets (read-only projection)
    knowledge_card: Dict[str, Any] = {"status": "ok", "seeded": 0, "reviewer_approved": 0, "total": 0}
    try:
        from project.store.knowledge_store import KnowledgeStore

        store = KnowledgeStore(db_path=store_db_path)
        proj = store.projection(trace_id="TR-PORTAL-ADMIN")
        episodes = proj.episodes or []
        seeded = 0
        approved = 0
        assets = set()
        for ep in episodes:
            prov = _classify_provenance(getattr(ep, "verified_by", None))
            if prov == "seeded":
                seeded += 1
            elif prov == "reviewer-approved":
                approved += 1
            mid = getattr(ep, "machine_id", None)
            if mid:
                assets.add(str(mid))
        knowledge_card["seeded"] = seeded
        knowledge_card["reviewer_approved"] = approved
        knowledge_card["total"] = len(episodes)
        if machines_card.get("status") == "ok":
            machines_card["assets"] = sorted(assets)
    except Exception as exc:
        knowledge_card = {"status": "unavailable", "error": str(exc), "seeded": 0, "reviewer_approved": 0, "total": 0}

    # 4. Pending reviews (read-only)
    pending_card: Dict[str, Any] = {"status": "ok", "pending_count": 0}
    try:
        from project.store.review_queue import ReviewQueue

        queue = ReviewQueue(db_path=queue_db_path)
        pending_items = queue.list_items(status="pending", limit=5000)
        pending_card["pending_count"] = len(pending_items)
    except Exception as exc:
        pending_card = {"status": "unavailable", "error": str(exc), "pending_count": 0}

    # 5. Recent portal activity
    audit_rows = conn.execute(
        """
        SELECT id, username, role, action, target, created_at
        FROM portal_audit
        ORDER BY id DESC
        LIMIT 15
        """
    ).fetchall()

    return {
        "users_by_role": users_by_role,
        "machines": machines_card,
        "knowledge": knowledge_card,
        "pending_reviews": pending_card,
        "recent_audit": [dict(r) for r in audit_rows],
    }


def run_consistency_check(
    principal: Optional[Principal],
    *,
    store_db_path: Optional[Path] = None,
    queue_db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Read-only consistency check across ReviewQueue and KnowledgeStore."""
    require(principal, "admin:dashboard")
    from project.store.knowledge_store import KnowledgeStore
    from project.store.review_queue import ReviewQueue

    store = KnowledgeStore(db_path=store_db_path)
    queue = ReviewQueue(db_path=queue_db_path, store=store)

    episodes = store.projection(trace_id="TR-PORTAL-CONSISTENCY").episodes or []
    store_ids = {str(getattr(ep, "episode_id", "")) for ep in episodes if getattr(ep, "episode_id", None)}
    all_items = queue.list_items(status=None, limit=10000)

    queue_items_missing_store: List[Dict[str, Any]] = []
    approved_missing_store: List[Dict[str, Any]] = []
    for item in all_items:
        ep_id = getattr(item, "episode_id", None)
        status = getattr(item, "status", "")
        if ep_id and str(ep_id) not in store_ids:
            entry = {"item_id": item.item_id, "episode_id": str(ep_id), "status": status}
            if status == "approved":
                approved_missing_store.append(entry)
            if status in {"approved", "published"}:
                queue_items_missing_store.append(entry)
        elif status == "approved" and not ep_id:
            entry = {"item_id": item.item_id, "episode_id": None, "status": status}
            approved_missing_store.append(entry)
            queue_items_missing_store.append(entry)

    invalid_provenance: List[Dict[str, Any]] = []
    for ep in episodes:
        vb = getattr(ep, "verified_by", None)
        if _classify_provenance(vb) not in {"seeded", "reviewer-approved"}:
            invalid_provenance.append({
                "episode_id": getattr(ep, "episode_id", ""),
                "verified_by": vb,
            })

    ok = not (queue_items_missing_store or approved_missing_store or invalid_provenance)
    return {
        "ok": ok,
        "total_queue_items": len(all_items),
        "total_store_episodes": len(episodes),
        "queue_items_missing_store": queue_items_missing_store,
        "approved_missing_store": approved_missing_store,
        "invalid_provenance": invalid_provenance,
    }


def list_audit_log(
    conn: sqlite3.Connection,
    principal: Optional[Principal],
    *,
    action: Optional[str] = None,
    username: Optional[str] = None,
    date_prefix: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Query `portal_audit` with optional filters, enforcing `admin:audit`."""
    require(principal, "admin:audit")
    clauses: List[str] = []
    params: List[Any] = []
    if action and action.strip():
        clauses.append("action = ?")
        params.append(action.strip())
    if username and username.strip():
        clauses.append("username = ?")
        params.append(username.strip())
    if date_prefix and date_prefix.strip():
        clauses.append("created_at LIKE ?")
        params.append(f"{date_prefix.strip()}%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    rows = conn.execute(
        f"""
        SELECT id, user_id, username, role, action, target, details_json, created_at
        FROM portal_audit
        {where_sql}
        ORDER BY id DESC
        LIMIT ?
        """,
        tuple(params),
    ).fetchall()
    return [dict(r) for r in rows]


def get_settings_info(
    principal: Optional[Principal],
    *,
    config_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return read-only non-secret portal settings, enforcing `admin:settings`."""
    require(principal, "admin:settings")
    storage_name = get_portal_storage_root().name
    model_name = "unknown"
    try:
        cfg_file = config_path or DEFAULT_CONFIG_PATH
        cfg = yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}
        model_name = str(
            (cfg.get("llm") or {}).get("model")
            or cfg.get("default_model")
            or "gemini-3.5-flash-lite"
        )
    except Exception:
        model_name = "unavailable"
    return {
        "storage_root_name": storage_name,
        "schema_version": SCHEMA_VERSION,
        "model_name": model_name,
    }
