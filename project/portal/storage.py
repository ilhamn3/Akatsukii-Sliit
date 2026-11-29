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
