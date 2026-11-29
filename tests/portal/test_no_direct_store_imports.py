"""AST-based check ensuring project/ui pages do not import project.store or project.review_queue directly."""

from __future__ import annotations

import ast
from pathlib import Path

UI_DIR = Path(__file__).resolve().parents[2] / "project" / "ui"


def test_no_direct_store_or_queue_imports_in_ui():
    violations: list[str] = []
    for py_file in sorted(UI_DIR.rglob("*.py")):
        rel = py_file.relative_to(UI_DIR).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("project.store") or alias.name.startswith("project.review_queue"):
                        violations.append(f"{rel}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith("project.store") or mod.startswith("project.review_queue"):
                    for alias in node.names:
                        violations.append(f"{rel}: from {mod} import {alias.name}")
    assert not violations, f"Direct store/queue imports found in project/ui: {violations}"
