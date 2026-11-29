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
    """Same rule as the knowledge pages' badge (services/knowledge.provenance_badge).

    'synthetic...' is seeded data (generator or fixture author); an empty or placeholder name is
    'unclassified' and reported by the consistency check; anything else is a reviewer.
    """
    from project.portal.services.knowledge import SEEDED, provenance_badge

    vb = str(verified_by or "").strip()
    if not vb or vb.lower() in {"unknown", "none"}:
        return "unclassified"
    return "seeded" if provenance_badge(vb)["badge"] == SEEDED else "reviewer-approved"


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
        # Canonical machine types are the keys of `machines` (the file's other top-level keys are
        # resolver settings such as version and replacements).
        m_map = raw_aliases.get("machines") or {}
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
            mid = getattr(getattr(ep, "record", None), "machine_id", None)  # VerifiedEpisode.record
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
    """Read-only consistency check across ReviewQueue and KnowledgeStore.

    `ReviewQueue.approve()` writes the store before it marks the item approved, and the two are
    separate SQLite files. The check reports both ways that can drift:

    * `approved_missing_store`: an approved queue item whose episode is not in the store;
    * `store_episode_not_approved`: a store episode that has queue items but none approved
      (the store write committed and the queue update did not).

    Seeded episodes never went through the queue, so an episode with no queue item at all is
    not an inconsistency. `invalid_provenance` lists episodes with an empty or placeholder
    `verified_by`.
    """
    require(principal, "admin:dashboard")
    from project.store.knowledge_store import KnowledgeStore
    from project.store.review_queue import ReviewQueue

    store = KnowledgeStore(db_path=store_db_path)
    queue = ReviewQueue(db_path=queue_db_path, store=store)

    episodes = store.projection(trace_id="TR-PORTAL-CONSISTENCY").episodes or []
    store_ids = {str(ep.episode_id) for ep in episodes}
    all_items = queue.list_items(status=None, limit=100000)

    approved_missing_store: List[Dict[str, Any]] = []
    by_episode: Dict[str, List[Any]] = {}
    for item in all_items:
        ep_id = str(item.episode_id) if item.episode_id else None
        if ep_id:
            by_episode.setdefault(ep_id, []).append(item)
        if item.status == "approved" and (not ep_id or ep_id not in store_ids):
            approved_missing_store.append({"item_id": item.item_id, "episode_id": ep_id, "status": item.status})

    store_episode_not_approved: List[Dict[str, Any]] = []
    for ep_id in sorted(store_ids & set(by_episode)):
        items = by_episode[ep_id]
        if not any(i.status == "approved" for i in items):
            store_episode_not_approved.append({
                "episode_id": ep_id,
                "queue_items": [{"item_id": i.item_id, "status": i.status} for i in items],
            })

    invalid_provenance = [
        {"episode_id": ep.episode_id, "verified_by": ep.verified_by}
        for ep in episodes if _classify_provenance(ep.verified_by) == "unclassified"
    ]

    ok = not (approved_missing_store or store_episode_not_approved or invalid_provenance)
    return {
        "ok": ok,
        "total_queue_items": len(all_items),
        "total_store_episodes": len(episodes),
        "approved_missing_store": approved_missing_store,
        "store_episode_not_approved": store_episode_not_approved,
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
    """Read-only, non-secret settings, enforcing `admin:settings`.

    The model comes from the environment the LLM client reads (LLM_PROVIDER, GEMINI_MODEL or
    PRIMARY_LLM_MODEL); config.yaml has no model setting. Thresholds are read from config.yaml
    (benchmark-frozen; never written here). API keys are never read or returned.
    """
    require(principal, "admin:settings")
    import os

    storage_name = get_portal_storage_root().name
    provider = (os.getenv("LLM_PROVIDER") or "gemini").strip().lower()
    model_var = "GEMINI_MODEL" if provider == "gemini" else "PRIMARY_LLM_MODEL"
    model = (os.getenv(model_var) or "").strip()
    model_name = f"{provider}:{model}" if model else f"{provider}: {model_var} not set (client default applies)"
    thresholds: Dict[str, Any] = {}
    try:
        cfg_file = config_path or DEFAULT_CONFIG_PATH
        cfg = yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}
        system = cfg.get("system") or {}
        for key in ("abstention_similarity_threshold", "safety_max_revision_loops", "confidence_threshold_review",
                    "duplicate_similarity_threshold", "llm_only_concerns_block", "retrieval_backend"):
            if key in system:
                thresholds[key] = system[key]
        for key, value in (cfg.get("retrieval") or {}).items():
            thresholds[f"retrieval.{key}"] = value
    except Exception as exc:
        thresholds = {"status": f"unavailable ({type(exc).__name__})"}
    knowledge_root = os.getenv("FACTORY_MEMORY_STORAGE")
    return {
        "storage_root_name": storage_name,
        "knowledge_root_name": Path(knowledge_root).name if knowledge_root else None,
        "schema_version": SCHEMA_VERSION,
        "model_name": model_name,
        "fake_llm": os.getenv("FACTORY_FAKE_LLM") == "1",
        "thresholds": thresholds,
    }
