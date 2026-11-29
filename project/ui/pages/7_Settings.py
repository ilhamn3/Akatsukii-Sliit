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

    st.title("⚙️ Portal Settings (Read-Only)")
    info = admin_stats.get_settings_info(principal)
    st.text(f"Storage root name: {info['storage_root_name']}")
    st.text(f"Portal schema version: {info['schema_version']}")
    st.text(f"Configured model: {info['model_name']}")


main()
