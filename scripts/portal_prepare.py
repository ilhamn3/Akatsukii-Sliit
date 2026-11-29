"""Prepare an isolated KnowledgeStore copy and portal database for local demo runs.

Usage:
    python scripts/portal_prepare.py [--source .local-data/store] \
        [--store-dest .local-data/portal-store] [--portal-root .local-data/portal-demo] [--force]
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import secrets
import shutil
import sys
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.portal.auth import create_user  # noqa: E402
from project.portal.db import ensure_schema, get_portal_db  # noqa: E402
from project.portal.storage import validate_portal_knowledge_store, validate_portal_storage_root  # noqa: E402


def _resolve_repo_path(p: Path) -> Path:
    return p if p.is_absolute() else (ROOT / p)


def _sha256_manifest(directory: Path) -> Dict[str, str]:
    manifest: Dict[str, str] = {}
    for file_path in sorted(directory.rglob("*")):
        if file_path.is_file():
            h = hashlib.sha256()
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    h.update(chunk)
            manifest[file_path.relative_to(directory).as_posix()] = h.hexdigest()
    return manifest


def prepare_portal(
    *,
    source: Path,
    store_dest: Path,
    portal_root: Path,
    force: bool = False,
) -> Tuple[Path, Path, List[Tuple[str, str, str]]]:
    """Copy `source` store to `store_dest`, bootstrap `portal.sqlite3`, and seed 3 demo accounts."""
    src = _resolve_repo_path(source).resolve()
    dest = _resolve_repo_path(store_dest).resolve()
    portal_dir = _resolve_repo_path(portal_root).resolve()

    if not src.exists() or not src.is_dir():
        raise FileNotFoundError(f"Source store directory does not exist: {src}")

    # Validate destinations do not overlap source or each other
    validate_portal_storage_root(portal_dir, forbidden_roots=[src, dest])
    validate_portal_knowledge_store(dest, portal_root=portal_dir)
    if src == dest or src in dest.parents or dest in src.parents:
        raise ValueError(f"Store destination ({dest}) must not overlap source ({src}).")

    # KnowledgeStore opens <FACTORY_MEMORY_STORAGE>/store/repairs.sqlite3, so the copied store folder
    # must land at <dest>/store. Accept either the store folder itself (default `.local-data/store`)
    # or a storage root that contains it.
    if (src / "repairs.sqlite3").is_file():
        store_src = src
    elif (src / "store" / "repairs.sqlite3").is_file():
        store_src = src / "store"
    else:
        raise FileNotFoundError(f"No repairs.sqlite3 in {src} or {src / 'store'}; pass the store folder as --source.")

    if dest.exists():
        if not force:
            raise FileExistsError(
                f"Destination store already exists: {dest}. Pass --force to overwrite."
            )
        shutil.rmtree(dest)

    before_manifest = _sha256_manifest(src)
    shutil.copytree(store_src, dest / "store")
    after_manifest = _sha256_manifest(src)
    if before_manifest != after_manifest:
        raise RuntimeError(
            f"Source store manifest changed during copy ({src})! Aborting."
        )

    portal_dir.mkdir(parents=True, exist_ok=True)
    conn = get_portal_db(storage_root=portal_dir)
    created_accounts: List[Tuple[str, str, str]] = []
    try:
        ensure_schema(conn)
        for username, role in (("worker", "Worker"), ("reviewer", "Reviewer"), ("admin", "Admin")):
            existing = conn.execute(
                "SELECT 1 FROM users WHERE username = ?", (username,)
            ).fetchone()
            if existing is None:
                pw = secrets.token_urlsafe(12)
                create_user(conn, username, pw, role)
                created_accounts.append((username, role, pw))
    finally:
        conn.close()

    return dest, portal_dir, created_accounts


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(".local-data/store"))
    parser.add_argument("--store-dest", type=Path, default=Path(".local-data/portal-store"))
    parser.add_argument("--portal-root", type=Path, default=Path(".local-data/portal-demo"))
    parser.add_argument("--force", action="store_true", help="Overwrite --store-dest if it exists")
    args = parser.parse_args(argv)

    try:
        dest, portal_dir, accounts = prepare_portal(
            source=args.source,
            store_dest=args.store_dest,
            portal_root=args.portal_root,
            force=args.force,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Prepared portal store: {dest}")
    print(f"Prepared portal root : {portal_dir}")
    if accounts:
        print("\nGenerated one-time demo passwords (shown once, not saved to disk):")
        for username, role, pw in accounts:
            print(f"  {role:8s} | username={username} | password={pw}")
    else:
        print("\nDemo accounts (worker, reviewer, admin) already exist in portal.sqlite3.")

    print("\nRun next (bash):")
    print(f'  export PORTAL_STORAGE_ROOT="{portal_dir}"')
    print(f'  export FACTORY_MEMORY_STORAGE="{dest}"')
    print("\nRun next (PowerShell):")
    print(f'  $env:PORTAL_STORAGE_ROOT = "{portal_dir}"')
    print(f'  $env:FACTORY_MEMORY_STORAGE = "{dest}"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
