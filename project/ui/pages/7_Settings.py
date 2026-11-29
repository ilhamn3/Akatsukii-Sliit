"""Admin Settings page (read-only, no secrets or API keys)."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Optional

import streamlit as st

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.portal.auth import Principal  # noqa: E402
from project.portal.rbac import AuthorizationError, require  # noqa: E402
from project.portal.services import admin_stats  # noqa: E402
from project.ui import theme  # noqa: E402

try:
    st.set_page_config(page_title="Settings", page_icon="⚙️", layout="wide")
except Exception:
    pass


def main() -> None:
    principal: Optional[Principal] = st.session_state.get("principal")
    try:
        require(principal, "admin:settings")
    except AuthorizationError as exc:
        st.error(str(exc))
        st.stop()
        return

    theme.section_header("ADMIN CONSOLE // SETTINGS (READ-ONLY)")
    st.title("⚙️ Portal Settings (Read-Only)")
    info = admin_stats.get_settings_info(principal)
    st.caption("Read-only during the benchmark period. Secrets and API keys are never shown.")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        theme.card("Portal Storage Root", info["storage_root_name"], "PORTAL_STORAGE_ROOT", accent="admin")
    with c2:
        theme.card("Knowledge Store Root", info.get("knowledge_root_name") or "not set", "FACTORY_MEMORY_STORAGE", accent="info")
    with c3:
        theme.card("Schema Version", f"v{info['schema_version']}", "portal.sqlite3", accent="neutral")
    with c4:
        theme.card("Configured LLM", info["model_name"], "config.yaml", accent="neutral")
    if info.get("fake_llm"):
        st.warning("FACTORY_FAKE_LLM=1: answers and extractions use the offline fake LLM.")
    theme.section_header("THRESHOLDS (PROJECT/CORE/CONFIG.YAML)")
    for key, value in (info.get("thresholds") or {}).items():
        st.text(f"{key}: {value}")


main()
