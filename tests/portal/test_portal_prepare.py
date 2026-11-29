"""Tests for scripts/portal_prepare.py."""

from __future__ import annotations

from pathlib import Path
import re

from project.portal.auth import login
from project.portal.db import get_portal_db
from scripts import portal_prepare


def test_portal_prepare_copies_store_keeps_source_untouched_and_never_writes_passwords(tmp_path: Path, capsys):
    source = tmp_path / "bench_store"
    source.mkdir()
    (source / "repairs.sqlite3").write_bytes(b"fake-sqlite-bytes-123")
    (source / "index.faiss").write_bytes(b"fake-faiss-bytes-456")

    store_dest = tmp_path / "portal-store"
    portal_root = tmp_path / "portal-demo"

    rc = portal_prepare.main([
        "--source", str(source),
        "--store-dest", str(store_dest),
        "--portal-root", str(portal_root),
    ])
    assert rc == 0
    out = capsys.readouterr().out

    # Export commands printed for both bash and PowerShell
    assert "export PORTAL_STORAGE_ROOT=" in out
    assert "export FACTORY_MEMORY_STORAGE=" in out
    assert "$env:PORTAL_STORAGE_ROOT =" in out
    assert "$env:FACTORY_MEMORY_STORAGE =" in out

    # Source untouched and copied to dest
    # Copied to <dest>/store, where KnowledgeStore looks under FACTORY_MEMORY_STORAGE=<dest>.
    assert (store_dest / "store" / "repairs.sqlite3").read_bytes() == b"fake-sqlite-bytes-123"
    assert (store_dest / "store" / "index.faiss").read_bytes() == b"fake-faiss-bytes-456"
    assert (source / "repairs.sqlite3").read_bytes() == b"fake-sqlite-bytes-123"

    # Extract printed passwords and verify they work in login() and are NOT stored in plain text on disk
    creds = re.findall(r"username=(\w+)\s*\|\s*password=(\S+)", out)
    assert len(creds) == 3
    passwords = [pw for _, pw in creds]

    for f in list(portal_root.rglob("*")) + list(store_dest.rglob("*")):
        if f.is_file():
            raw = f.read_bytes()
            for pw in passwords:
                assert pw.encode("utf-8") not in raw, f"Plaintext password leaked in {f}"

    conn = get_portal_db(storage_root=portal_root)
    try:
        for username, pw in creds:
            p = login(conn, username, pw)
            assert p.username == username
    finally:
        conn.close()

    # Refuses when store_dest already exists without --force
    rc_dup = portal_prepare.main([
        "--source", str(source),
        "--store-dest", str(store_dest),
        "--portal-root", str(portal_root),
    ])
    assert rc_dup == 1

    # Succeeds with --force
    rc_force = portal_prepare.main([
        "--source", str(source),
        "--store-dest", str(store_dest),
        "--portal-root", str(portal_root),
        "--force",
    ])
    assert rc_force == 0


def test_prepared_store_is_the_one_the_portal_opens(tmp_path: Path, monkeypatch):
    """A real KnowledgeStore: after prepare, FACTORY_MEMORY_STORAGE=<dest> sees the copied episodes."""
    import json

    from project.store.knowledge_store import KnowledgeStore
    from project.store.models import VerifiedEpisode
    from tests.validation_helpers import HashEmbedder

    bench_root = tmp_path / "bench"
    seeded = KnowledgeStore(bench_root / "store" / "repairs.sqlite3", embedder=HashEmbedder())
    fixture = Path(__file__).parents[1] / "fixtures" / "store" / "verified_episodes.json"
    for e in json.loads(fixture.read_text(encoding="utf-8")):
        seeded.put_verified(VerifiedEpisode.model_validate(e), trace_id="TR-TEST-SEED")

    dest = tmp_path / "portal-store"
    for source in (bench_root / "store", bench_root):   # the store folder, or a root containing it
        rc = portal_prepare.main(["--source", str(source), "--store-dest", str(dest),
                                  "--portal-root", str(tmp_path / "portal-demo"), "--force"])
        assert rc == 0
        monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(dest))
        opened = KnowledgeStore(embedder=HashEmbedder())   # default path, as the portal opens it
        assert opened.db.path == (dest / "store" / "repairs.sqlite3")
        episodes, _ = opened.snapshot(trace_id="TR-TEST-READ")
        assert {e.episode_id for e in episodes} == {"SYN-CONVEYOR-01", "SYN-COMPRESSOR-01"}

    assert portal_prepare.main(["--source", str(tmp_path / "empty"), "--store-dest", str(tmp_path / "x"),
                                "--portal-root", str(tmp_path / "pd2")]) == 1
