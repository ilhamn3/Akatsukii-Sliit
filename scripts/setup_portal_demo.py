"""Set up the portal demo: its own knowledge store (the n400 seeded data) and three demo accounts.

Layout (two separate folders, as the portal storage guard requires):

  .local-data/portal-store   knowledge store the portal chat and Knowledge Search read
                             (FACTORY_MEMORY_STORAGE). Loaded from project/data/expanded/n400;
                             never the benchmark store (.local-data/store).
  .local-data/portal-demo    portal.sqlite3: users, chat log, feedback, reports (PORTAL_STORAGE_ROOT)

Accounts come from environment variables only. There are no default passwords, and passwords are
never printed or written anywhere except as scrypt hashes in portal.sqlite3:

  PORTAL_ADMIN_USER            PORTAL_ADMIN_PASSWORD
  PORTAL_DEMO_REVIEWER_USER    PORTAL_DEMO_REVIEWER_PASSWORD
  PORTAL_DEMO_WORKER_USER      PORTAL_DEMO_WORKER_PASSWORD

Run it again at any time: existing records and existing accounts are left as they are.

  python scripts/setup_portal_demo.py               # store + accounts
  python scripts/setup_portal_demo.py --skip-store  # accounts only
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.portal.storage import DEFAULT_BENCHMARK_STORE, DEFAULT_KNOWLEDGE_STORE  # noqa: E402

DEFAULT_PORTAL_ROOT = ROOT / ".local-data" / "portal-demo"
DEFAULT_STORE_ROOT = ROOT / ".local-data" / "portal-store"
MODEL_CACHE = Path("cache") / "sentence-transformers"

ACCOUNTS: List[Tuple[str, str, str]] = [
    ("Admin", "PORTAL_ADMIN_USER", "PORTAL_ADMIN_PASSWORD"),
    ("Reviewer", "PORTAL_DEMO_REVIEWER_USER", "PORTAL_DEMO_REVIEWER_PASSWORD"),
    ("Worker", "PORTAL_DEMO_WORKER_USER", "PORTAL_DEMO_WORKER_PASSWORD"),
]


class SetupError(RuntimeError):
    pass


def _abs(p: Path | str) -> Path:
    p = Path(p)
    return (p if p.is_absolute() else ROOT / p).resolve()


def _overlap(a: Path, b: Path) -> bool:
    return a == b or b in a.parents or a in b.parents


def check_layout(portal_root: Path, store_root: Path) -> None:
    """The store must not be the benchmark store, and the two roots must not overlap."""
    for forbidden in (DEFAULT_BENCHMARK_STORE.resolve(),):
        if _overlap(store_root, forbidden):
            raise SetupError(f"Refusing to use the benchmark store as the portal store: {store_root}")
    if _overlap(portal_root, store_root):
        raise SetupError(f"Portal root and store root must be separate folders: {portal_root} / {store_root}")
    for forbidden in (DEFAULT_BENCHMARK_STORE.resolve(), DEFAULT_KNOWLEDGE_STORE.resolve()):
        if _overlap(portal_root, forbidden):
            raise SetupError(f"Portal root must not be inside a knowledge store: {portal_root}")


def accounts_from_env(env: Optional[Dict[str, str]] = None) -> List[Tuple[str, str, str]]:
    """(role, username, password) for each demo account. Raises listing every missing variable."""
    env = dict(os.environ) if env is None else env
    missing, out = [], []
    for role, user_var, pw_var in ACCOUNTS:
        user, pw = (env.get(user_var) or "").strip(), env.get(pw_var) or ""
        if not user:
            missing.append(user_var)
        if not pw:
            missing.append(pw_var)
        out.append((role, user, pw))
    if missing:
        raise SetupError("Set these environment variables first (no defaults, nothing is stored in Git): "
                         + ", ".join(missing))
    return out


def create_accounts(portal_root: Path, accounts: List[Tuple[str, str, str]]) -> List[str]:
    """Create missing accounts. Existing usernames are left untouched. Returns a report per account."""
    from project.portal.auth import create_user
    from project.portal.db import ensure_schema, get_portal_db

    conn = get_portal_db(storage_root=portal_root)
    report = []
    try:
        ensure_schema(conn)
        for role, user, pw in accounts:
            row = conn.execute("SELECT role FROM users WHERE username = ?", (user,)).fetchone()
            if row is not None:
                note = "" if row["role"] == role else f" (existing role is {row['role']}; not changed)"
                report.append(f"{role:<8} {user}: already exists{note}")
                continue
            create_user(conn, user, pw, role)
            report.append(f"{role:<8} {user}: created")
    finally:
        conn.close()
    return report


def find_model_cache(store_root: Path) -> Optional[Path]:
    """An existing local MiniLM cache to copy, so the demo store does not download the model again."""
    candidates = []
    if os.getenv("FACTORY_MEMORY_STORAGE"):
        candidates.append(_abs(os.environ["FACTORY_MEMORY_STORAGE"]) / MODEL_CACHE)
    candidates.append(DEFAULT_KNOWLEDGE_STORE / MODEL_CACHE)
    for c in candidates:
        if c.is_dir() and any(c.iterdir()) and not _overlap(c, store_root):
            return c
    return None


def load_demo_store(store_root: Path, size: str, *, local_files_only: bool) -> Dict[str, int]:
    """Load the seeded episodes into the portal store (idempotent: existing records are skipped)."""
    target_cache = store_root / MODEL_CACHE
    source_cache = find_model_cache(store_root)
    if source_cache is not None and not target_cache.exists():
        shutil.copytree(source_cache, target_cache)
    os.environ["FACTORY_MEMORY_STORAGE"] = str(store_root)   # the store and embedder read this
    sys.path.insert(0, str(ROOT / "scripts"))
    from load_expanded_store import load_store
    return load_store(size, db_path=store_root / "store" / "repairs.sqlite3", local_files_only=local_files_only)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--portal-root", default=str(DEFAULT_PORTAL_ROOT))
    ap.add_argument("--store-root", default=str(DEFAULT_STORE_ROOT))
    ap.add_argument("--size", choices=["n100", "n400", "n2000"], default="n400")
    ap.add_argument("--skip-store", action="store_true", help="only create the accounts")
    ap.add_argument("--local-files-only", action="store_true", help="never download the embedding model")
    args = ap.parse_args(argv)

    portal_root, store_root = _abs(args.portal_root), _abs(args.store_root)
    try:
        check_layout(portal_root, store_root)
        accounts = accounts_from_env()
        if not args.skip_store:
            result = load_demo_store(store_root, args.size, local_files_only=args.local_files_only)
            print(f"Store {store_root}: {result.get('total_in_store')} records "
                  f"({result.get('existing_before')} already there)")
        for line in create_accounts(portal_root, accounts):
            print(line)
    except SetupError as exc:
        print(f"setup_portal_demo: {exc}", file=sys.stderr)
        return 2
    print("\nStart the portal with:")
    print(f'  $env:FACTORY_MEMORY_STORAGE = "{store_root}"')
    print(f'  $env:PORTAL_STORAGE_ROOT = "{portal_root}"')
    print("  streamlit run project/ui/app.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
