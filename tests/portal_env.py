"""Shared isolation for portal and UI tests (used by tests/portal/conftest.py and tests/ui/conftest.py).

Every test gets its own portal root (PORTAL_STORAGE_ROOT) and knowledge-store root
(FACTORY_MEMORY_STORAGE) in sibling temp folders, and its own trace file. Without this:

* activation sets FACTORY_MEMORY_STORAGE to the machine's `.local-data`, which on some layouts
  also holds pytest's temp folders, so the portal storage guard refuses every temp root;
* a page test that forgets PORTAL_STORAGE_ROOT writes into the real `.local-data/portal-demo`;
* agent runs append test traces to the real `logs/audit_trace.jsonl`.

Tests that need other values still set them with monkeypatch; theirs win.
"""

from __future__ import annotations

import pytest

from project.core.trace import TraceLogger


@pytest.fixture(autouse=True)
def isolated_portal_env(monkeypatch, tmp_path_factory):
    roots = tmp_path_factory.mktemp("portal-env")
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(roots / "portal-demo"))
    monkeypatch.setenv("FACTORY_MEMORY_STORAGE", str(roots / "portal-store"))
    monkeypatch.delenv("FACTORY_MEMORY_BENCHMARK_STORE", raising=False)
    monkeypatch.setattr(TraceLogger, "_instance", TraceLogger(str(roots / "audit_trace.jsonl")))
    return roots
