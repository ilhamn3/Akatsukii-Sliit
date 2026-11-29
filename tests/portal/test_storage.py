"""Tests for project.portal.storage."""

from __future__ import annotations

from pathlib import Path
import pytest

from project.portal.storage import (
    DEFAULT_BENCHMARK_STORE,
    StorageGuardError,
    portal_db_path,
    validate_portal_storage_root,
)


def test_refuses_benchmark_store_and_subdirectories():
    with pytest.raises(StorageGuardError):
        validate_portal_storage_root(".local-data/store")

    with pytest.raises(StorageGuardError):
        validate_portal_storage_root(".factory_memory")

    with pytest.raises(StorageGuardError):
        validate_portal_storage_root(DEFAULT_BENCHMARK_STORE)

    with pytest.raises(StorageGuardError):
        validate_portal_storage_root(DEFAULT_BENCHMARK_STORE / "nested")


def test_refuses_env_benchmark_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(DEFAULT_BENCHMARK_STORE))
    with pytest.raises(StorageGuardError):
        validate_portal_storage_root()

    # (a) FACTORY_MEMORY_STORAGE=<tmp>/store and PORTAL_STORAGE_ROOT=<tmp>/store -> StorageGuardError
    store_dir = tmp_path / "store"
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(store_dir))
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(store_dir))
    with pytest.raises(StorageGuardError):
        validate_portal_storage_root()

    # (b) PORTAL_STORAGE_ROOT=<tmp>/store/sub -> StorageGuardError
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(store_dir / "sub"))
    with pytest.raises(StorageGuardError):
        validate_portal_storage_root()

    # (c) PORTAL_STORAGE_ROOT=<tmp> containing the store -> StorageGuardError
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(tmp_path))
    with pytest.raises(StorageGuardError):
        validate_portal_storage_root()

    # (d) FACTORY_MEMORY_STORAGE set and PORTAL_STORAGE_ROOT unset -> default portal-demo path
    monkeypatch.delenv("PORTAL_STORAGE_ROOT", raising=False)
    from project.portal.storage import DEFAULT_PORTAL_STORAGE

    resolved = validate_portal_storage_root()
    assert resolved == DEFAULT_PORTAL_STORAGE.resolve()
    assert resolved != store_dir.resolve()

    # (e) PORTAL_STORAGE_ROOT=.factory_memory -> StorageGuardError
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", ".factory_memory")
    with pytest.raises(StorageGuardError):
        validate_portal_storage_root()


def test_validate_portal_knowledge_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from project.portal.storage import validate_portal_knowledge_store

    portal_root = tmp_path / "portal-demo"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(portal_root))

    # unset -> error
    monkeypatch.delenv("FACTORY_MEMORY_STORAGE", raising=False)
    with pytest.raises(StorageGuardError):
        validate_portal_knowledge_store(portal_root=portal_root)

    # equals .local-data/store -> error
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", ".local-data/store")
    with pytest.raises(StorageGuardError):
        validate_portal_knowledge_store(portal_root=portal_root)

    # equals .factory_memory -> error
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", ".factory_memory")
    with pytest.raises(StorageGuardError):
        validate_portal_knowledge_store(portal_root=portal_root)

    # overlaps portal root -> error
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(portal_root))
    with pytest.raises(StorageGuardError):
        validate_portal_knowledge_store(portal_root=portal_root)

    # valid separate dir -> ok
    portal_store = tmp_path / "portal-store"
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(portal_store))
    assert validate_portal_knowledge_store(portal_root=portal_root) == portal_store.resolve()


def test_allows_dedicated_portal_root(tmp_path: Path):
    portal_root = tmp_path / "portal-demo"
    db_file = portal_db_path(portal_root)
    assert db_file == portal_root.resolve() / "portal.sqlite3"
    assert portal_root.is_dir()
