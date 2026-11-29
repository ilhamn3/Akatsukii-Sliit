"""Tests for scripts/setup_portal_demo.py (no model download, temp folders only)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest

from project.portal.auth import login
from project.portal.db import get_portal_db
from project.portal.storage import DEFAULT_BENCHMARK_STORE

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "setup_portal_demo.py"
spec = importlib.util.spec_from_file_location("setup_portal_demo", SCRIPT)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)

ENV = {
    "PORTAL_ADMIN_USER": "demo_admin", "PORTAL_ADMIN_PASSWORD": "adm-Secret-1",
    "PORTAL_DEMO_REVIEWER_USER": "demo_reviewer", "PORTAL_DEMO_REVIEWER_PASSWORD": "rev-Secret-2",
    "PORTAL_DEMO_WORKER_USER": "demo_worker", "PORTAL_DEMO_WORKER_PASSWORD": "wrk-Secret-3",
}


@pytest.fixture
def env(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("FACTORY_MEMORY_STORAGE", raising=False)
    return ENV


def test_missing_variables_are_all_listed_and_there_are_no_defaults():
    with pytest.raises(setup.SetupError) as exc:
        setup.accounts_from_env({"PORTAL_ADMIN_USER": "a"})
    msg = str(exc.value)
    for var in ("PORTAL_ADMIN_PASSWORD", "PORTAL_DEMO_REVIEWER_USER", "PORTAL_DEMO_REVIEWER_PASSWORD",
                "PORTAL_DEMO_WORKER_USER", "PORTAL_DEMO_WORKER_PASSWORD"):
        assert var in msg
    assert "PORTAL_ADMIN_USER," not in msg


@pytest.mark.parametrize("portal,store", [
    ("portal", str(DEFAULT_BENCHMARK_STORE)),           # benchmark store as portal store
    ("same", "same"),                                    # one folder for both
    ("outer", "outer/store"),                            # nested
])
def test_layout_guard(tmp_path, portal, store):
    p = Path(portal) if Path(portal).is_absolute() else tmp_path / portal
    s = Path(store) if Path(store).is_absolute() else tmp_path / store
    with pytest.raises(setup.SetupError):
        setup.check_layout(p.resolve(), s.resolve())


def test_accounts_created_once_and_can_log_in(tmp_path, env, capsys):
    root, store = tmp_path / "portal-demo", tmp_path / "portal-store"
    assert setup.main(["--portal-root", str(root), "--store-root", str(store), "--skip-store"]) == 0
    first = capsys.readouterr().out
    assert first.count(": created") == 3
    assert setup.main(["--portal-root", str(root), "--store-root", str(store), "--skip-store"]) == 0
    second = capsys.readouterr().out
    assert second.count("already exists") == 3 and ": created" not in second
    for secret in (v for k, v in ENV.items() if k.endswith("PASSWORD")):
        assert secret not in first + second                        # passwords never printed
    conn = get_portal_db(storage_root=root)
    try:
        roles = {login(conn, ENV[u], ENV[p]).role for _, u, p in setup.ACCOUNTS}
        assert roles == {"Admin", "Reviewer", "Worker"}
        stored = " ".join(r[0] for r in conn.execute("SELECT password_hash FROM users"))
        assert not any(ENV[p] in stored for _, _, p in setup.ACCOUNTS)  # only hashes stored
    finally:
        conn.close()


def test_existing_user_with_other_role_is_not_changed(tmp_path, env, capsys):
    root = tmp_path / "portal-demo"
    setup.create_accounts(root, [("Worker", "demo_reviewer", "x-pw-1")])
    report = setup.create_accounts(root, setup.accounts_from_env())
    assert any("demo_reviewer: already exists (existing role is Worker" in line for line in report)


def test_missing_env_exits_with_error(tmp_path, monkeypatch, capsys):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    assert setup.main(["--portal-root", str(tmp_path / "p"), "--store-root", str(tmp_path / "s"),
                       "--skip-store"]) == 2
    assert "PORTAL_DEMO_WORKER_PASSWORD" in capsys.readouterr().err
    assert not (tmp_path / "p" / "portal.sqlite3").exists()


def test_store_load_targets_the_portal_store_and_reuses_model_cache(tmp_path, env, monkeypatch):
    store = (tmp_path / "portal-store").resolve()
    cache_src = tmp_path / "old-root" / "cache" / "sentence-transformers"
    cache_src.mkdir(parents=True)
    (cache_src / "model.bin").write_text("x")
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(tmp_path / "old-root"))
    calls = {}

    fake = type(sys)("load_expanded_store")
    def load_store(size, db_path=None, local_files_only=False):
        calls.update(size=size, db_path=db_path, local=local_files_only,
                     env=__import__("os").environ["FACTORY_MEMORY_STORAGE"])
        return {"total_in_store": 400, "existing_before": 0}
    fake.load_store = load_store
    monkeypatch.setitem(sys.modules, "load_expanded_store", fake)

    result = setup.load_demo_store(store, "n400", local_files_only=True)
    assert result["total_in_store"] == 400
    assert calls == {"size": "n400", "db_path": store / "store" / "repairs.sqlite3", "local": True,
                     "env": str(store)}
    assert (store / "cache" / "sentence-transformers" / "model.bin").exists()   # copied, not downloaded
