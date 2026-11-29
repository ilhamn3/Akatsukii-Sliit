"""AST-based check ensuring project/ui pages do not import project.store or project.review_queue directly."""

from __future__ import annotations

import ast
from pathlib import Path

UI_DIR = Path(__file__).resolve().parents[2] / "project" / "ui"

# Legacy exemption until Kavibarath's portal rework removes review_view from 1_Review_Queue.py.
LEGACY_EXEMPTIONS = {
    ("pages/1_Review_Queue.py", "project.store.review_view"),
}


def test_no_direct_store_or_queue_imports_in_ui():
    violations: list[str] = []
    for py_file in sorted(UI_DIR.rglob("*.py")):
        rel = py_file.relative_to(UI_DIR).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("project.store") or alias.name.startswith("project.review_queue"):
                        if (rel, alias.name) not in LEGACY_EXEMPTIONS:
                            violations.append(f"{rel}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith("project.store") or mod.startswith("project.review_queue"):
                    for alias in node.names:
                        full = f"{mod}.{alias.name}" if mod else alias.name
                        if (rel, full) not in LEGACY_EXEMPTIONS and (rel, mod) not in LEGACY_EXEMPTIONS:
                            violations.append(f"{rel}: from {mod} import {alias.name}")
    assert not violations, f"Direct store/queue imports found in project/ui: {violations}"
