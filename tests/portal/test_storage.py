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
        validate_portal_storage_root(DEFAULT_BENCHMARK_STORE)

    with pytest.raises(StorageGuardError):
        validate_portal_storage_root(DEFAULT_BENCHMARK_STORE / "nested")


def test_refuses_env_benchmark_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(DEFAULT_BENCHMARK_STORE))
    with pytest.raises(StorageGuardError):
        validate_portal_storage_root()

    custom_bench = tmp_path / "bench_store"
    monkeypatch.setenv("FACTORY_MEMORY_BENCHMARK_STORE", str(custom_bench))
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(custom_bench / "sub"))
    with pytest.raises(StorageGuardError):
        validate_portal_storage_root()


def test_allows_dedicated_portal_root(tmp_path: Path):
    portal_root = tmp_path / "portal-demo"
    db_file = portal_db_path(portal_root)
    assert db_file == portal_root.resolve() / "portal.sqlite3"
    assert portal_root.is_dir()
