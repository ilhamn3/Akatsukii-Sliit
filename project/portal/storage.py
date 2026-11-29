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
    `.local-data` sits beside the repository rather than inside it, so the repo-relative
    DEFAULT_BENCHMARK_STORE does not cover it), the folder named by
    `FACTORY_MEMORY_BENCHMARK_STORE`, and the repo-local default `.factory_memory`.
    """
    folder = Path(path).resolve().parent
    if folder.name == "store" and folder.parent.name == ".local-data":
        raise StorageGuardError(
            f"Refusing to use the benchmark store from the portal: {folder}. "
            "Run `python scripts/setup_portal_demo.py` (see the README Portal section) to create a separate portal store.")
    for blocked in _forbidden_knowledge_roots():
        if _paths_overlap(folder, blocked):
            raise StorageGuardError(
                f"Refusing to use {folder} from the portal (overlaps {blocked.resolve()}). "
                "Run `python scripts/setup_portal_demo.py` (see the README Portal section) to create a separate portal store.")


def validate_portal_knowledge_store(
    store_root: Optional[Path | str] = None,
    *,
    portal_root: Optional[Path | str] = None,
) -> Path:
    """Validate that FACTORY_MEMORY_STORAGE is explicitly set to an isolated portal store.

    Refuses to start if unset, if it overlaps `.local-data/store`,
    `FACTORY_MEMORY_BENCHMARK_STORE`, `.factory_memory`, or the portal root, or if the store or
    queue it implies sits in a `.local-data/store` folder anywhere (see
    `assert_knowledge_path_allowed`). Chat, Knowledge Search and the review pages all read this
    store, and every KnowledgeStore read writes an audit row there.
    """
    if store_root is None:
        env_val = os.getenv("FACTORY_MEMORY_STORAGE", "").strip()
        if not env_val:
            raise StorageGuardError(
                "FACTORY_MEMORY_STORAGE is not set. Run `python scripts/setup_portal_demo.py` "
                "(see the README Portal section) to prepare an isolated portal store and export FACTORY_MEMORY_STORAGE."
            )
        candidate = Path(env_val)
    else:
        candidate = Path(store_root)

    if not candidate.is_absolute():
        candidate = ROOT / candidate

    forbidden: list[Path] = [DEFAULT_BENCHMARK_STORE, DEFAULT_KNOWLEDGE_STORE]
    extra_bench = os.getenv("FACTORY_MEMORY_BENCHMARK_STORE")
    if extra_bench:
        forbidden.append(Path(extra_bench))

    resolved_portal = validate_portal_storage_root(portal_root) if portal_root is not None else validate_portal_storage_root()
    forbidden.append(resolved_portal)

    for forb in forbidden:
        forb_path = Path(forb)
        if not forb_path.is_absolute():
            forb_path = ROOT / forb_path
        if _paths_overlap(candidate, forb_path):
            raise StorageGuardError(
                f"Refusing to start portal: FACTORY_MEMORY_STORAGE ({candidate.resolve()}) "
                f"overlaps forbidden path ({forb_path.resolve()}). "
                "Run `python scripts/setup_portal_demo.py` (see the README Portal section) to create a separate portal store."
            )

    # KnowledgeStore and ReviewQueue live at <root>/store and <root>/review.
    assert_knowledge_path_allowed(candidate / "store" / "repairs.sqlite3")
    assert_knowledge_path_allowed(candidate / "review" / "review_queue.sqlite3")
    return candidate.resolve()


def validate_knowledge_storage_root() -> Path:
    """Alias of `validate_portal_knowledge_store()` for the current FACTORY_MEMORY_STORAGE."""
    return validate_portal_knowledge_store()
