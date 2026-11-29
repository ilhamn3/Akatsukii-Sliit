"""Portal storage-root guard and path helpers.

The portal must run on its own storage root (e.g. `.local-data/portal-demo`)
and must refuse to start if pointed at the benchmark store (`.local-data/store`).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Optional

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PORTAL_STORAGE = ROOT / ".local-data" / "portal-demo"
DEFAULT_BENCHMARK_STORE = ROOT / ".local-data" / "store"
DEFAULT_KNOWLEDGE_STORE = ROOT / ".factory_memory"


class StorageGuardError(RuntimeError):
    """Raised when the portal storage root points to or inside a forbidden benchmark store."""


def _paths_overlap(candidate: Path, forbidden: Path) -> bool:
    cand_res = candidate.resolve()
    forb_res = forbidden.resolve()
    return (
        cand_res == forb_res
        or forb_res in cand_res.parents
        or cand_res in forb_res.parents
    )


def validate_portal_storage_root(
    storage_root: Optional[Path | str] = None,
    *,
    forbidden_roots: Optional[Iterable[Path | str]] = None,
) -> Path:
    """Resolve and validate the portal storage root, refusing benchmark/store paths."""
    if storage_root is None:
        env_val = os.getenv("PORTAL_STORAGE_ROOT")
        candidate = Path(env_val) if env_val else DEFAULT_PORTAL_STORAGE
    else:
        candidate = Path(storage_root)

    if not candidate.is_absolute():
        candidate = ROOT / candidate

    forbidden = (
        list(forbidden_roots)
        if forbidden_roots is not None
        else [DEFAULT_BENCHMARK_STORE, DEFAULT_KNOWLEDGE_STORE]
    )
    for env_var in ("FACTORY_MEMORY_STORAGE", "FACTORY_MEMORY_BENCHMARK_STORE"):
        extra = os.getenv(env_var)
        if extra:
            forbidden.append(Path(extra))

    for forb in forbidden:
        forb_path = Path(forb)
        if not forb_path.is_absolute():
            forb_path = ROOT / forb_path
        if _paths_overlap(candidate, forb_path):
            raise StorageGuardError(
                f"Refusing to start portal on store path: {candidate.resolve()} "
                f"(overlaps with {forb_path.resolve()}). Use a dedicated portal root such as '.local-data/portal-demo'."
            )

    return candidate.resolve()


def get_portal_storage_root(storage_root: Optional[Path | str] = None) -> Path:
    """Validate and ensure the portal storage root directory exists."""
    resolved = validate_portal_storage_root(storage_root)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def portal_db_path(storage_root: Optional[Path | str] = None) -> Path:
    """Return the validated path to `portal.sqlite3` under the portal storage root."""
    return get_portal_storage_root(storage_root) / "portal.sqlite3"


def _forbidden_knowledge_roots() -> list[Path]:
    roots = [DEFAULT_BENCHMARK_STORE, DEFAULT_KNOWLEDGE_STORE]
    extra = os.getenv("FACTORY_MEMORY_BENCHMARK_STORE")
    if extra:
        roots.append(Path(extra))
    return [r if r.is_absolute() else ROOT / r for r in roots]


def assert_knowledge_path_allowed(path: Path | str) -> None:
    """Refuse a KnowledgeStore/ReviewQueue file the portal must never read or write.

    Forbidden: anything in a `.local-data/store` folder (the benchmark store; on some machines
    `.local-data` sits beside the repository rather than inside it), the folder named by
    `FACTORY_MEMORY_BENCHMARK_STORE`, and the repo-local default `.factory_memory`.
    """
    folder = Path(path).resolve().parent
    if folder.name == "store" and folder.parent.name == ".local-data":
        raise StorageGuardError(f"Refusing to use the benchmark store from the portal: {folder}")
    for blocked in _forbidden_knowledge_roots():
        if _paths_overlap(folder, blocked):
            raise StorageGuardError(
                f"Refusing to use {folder} from the portal (overlaps {blocked.resolve()}). "
                "Set FACTORY_MEMORY_STORAGE to the portal's own store (scripts/setup_portal_demo.py)."
            )


def validate_knowledge_storage_root() -> Path:
    """Check the KnowledgeStore root the chat, search and review pages will use (FACTORY_MEMORY_STORAGE).

    Every KnowledgeStore read writes an audit row, so the portal must refuse to start, not only to
    publish, when this points at the benchmark store or the repo-local default. Returns the root.
    """
    configured = os.getenv("FACTORY_MEMORY_STORAGE")
    if not configured:
        raise StorageGuardError(
            "FACTORY_MEMORY_STORAGE is not set, so the portal would use the repo-local default store "
            "(.factory_memory). Set it to the portal's own store (scripts/setup_portal_demo.py)."
        )
    root = Path(configured)
    if not root.is_absolute():
        root = ROOT / root
    assert_knowledge_path_allowed(root / "store" / "repairs.sqlite3")
    assert_knowledge_path_allowed(root / "review" / "review_queue.sqlite3")
    return root.resolve()
