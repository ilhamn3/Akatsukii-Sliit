"""Dark-navy visual theme helpers for the Factory Memory Portal.

All dynamic values passed to `card`, `chip`, `section_header`, and `status_strip`
are escaped via `html.escape` before rendering; CSS is strictly static.
"""

from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Any, Optional

import streamlit as st

ROLE_ACCENTS = {
    "Worker": "#22C55E",
    "Reviewer": "#3B82F6",
    "Admin": "#F59E0B",
}

_CHIP_KINDS = frozenset({
    "worker",
    "reviewer",
    "admin",
    "success",
    "warning",
    "danger",
    "info",
    "neutral",
})

_ACCENT_KINDS = frozenset({"worker", "reviewer", "admin", "success", "warning", "danger", "info", "neutral"})

_STATIC_CSS = """
<style>
.stApp {
    background-color: #0B1120;
    color: #E2E8F0;
}
section[data-testid="stSidebar"] {
    background-color: #080D1A;
    border-right: 1px solid #1E293B;
}
.fm-status-strip {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    background: #111A2E;
    border: 1px solid #1E293B;
    border-top: 3px solid var(--fm-role-accent, #2563EB);
    border-radius: 8px;
    padding: 8px 14px;
    margin-bottom: 14px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.80rem;
    color: #CBD5E1;
}
.fm-status-group {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
}
.fm-section-hdr {
    display: flex;
    align-items: center;
    justify-content: space-between;
    border-bottom: 1px solid #1E293B;
    padding-bottom: 6px;
    margin: 14px 0 10px 0;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #94A3B8;
}
.fm-card, div[data-testid="stMetric"] {
    background: #111A2E;
    border: 1px solid #1E293B;
    border-top: 2px solid var(--fm-role-accent, #2563EB);
    border-radius: 8px;
    padding: 12px 14px;
    margin-bottom: 10px;
}
.fm-card-worker { border-top: 2px solid #22C55E; }
.fm-card-reviewer { border-top: 2px solid #3B82F6; }
.fm-card-admin { border-top: 2px solid #F59E0B; }
.fm-card-success { border-top: 2px solid #22C55E; }
.fm-card-warning { border-top: 2px solid #F59E0B; }
.fm-card-danger { border-top: 2px solid #EF4444; }
.fm-card-info { border-top: 2px solid #38BDF8; }
.fm-card-neutral { border-top: 2px solid #334155; }
.fm-card-label {
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.72rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #94A3B8;
    margin-bottom: 4px;
}
.fm-card-value {
    font-size: 1.55rem;
    font-weight: 700;
    color: #F8FAFC;
    line-height: 1.2;
}
.fm-card-caption {
    font-size: 0.78rem;
    color: #94A3B8;
    margin-top: 4px;
}
.fm-chip {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    border: 1px solid transparent;
}
.fm-chip-worker { background: rgba(34, 197, 94, 0.14); color: #86EFAC; border-color: rgba(34, 197, 94, 0.35); }
.fm-chip-reviewer { background: rgba(59, 130, 246, 0.14); color: #93C5FD; border-color: rgba(59, 130, 246, 0.35); }
.fm-chip-admin { background: rgba(245, 158, 11, 0.14); color: #FCD34D; border-color: rgba(245, 158, 11, 0.35); }
.fm-chip-success { background: rgba(34, 197, 94, 0.14); color: #86EFAC; border-color: rgba(34, 197, 94, 0.35); }
.fm-chip-warning { background: rgba(245, 158, 11, 0.14); color: #FCD34D; border-color: rgba(245, 158, 11, 0.35); }
.fm-chip-danger { background: rgba(239, 68, 68, 0.14); color: #FCA5A5; border-color: rgba(239, 68, 68, 0.35); }
.fm-chip-info { background: rgba(56, 189, 248, 0.14); color: #7DD3FC; border-color: rgba(56, 189, 248, 0.35); }
.fm-chip-neutral { background: rgba(148, 163, 184, 0.14); color: #CBD5E1; border-color: rgba(148, 163, 184, 0.30); }
.fm-safety-box {
    background: rgba(245, 158, 11, 0.08);
    border: 1px solid rgba(245, 158, 11, 0.35);
    border-left: 4px solid #F59E0B;
    border-radius: 8px;
    padding: 10px 14px;
    margin: 8px 0 12px 0;
}
.fm-login-box {
    background: #111A2E;
    border: 1px solid #1E293B;
    border-top: 3px solid #2563EB;
    border-radius: 10px;
    padding: 18px 20px 10px 20px;
    margin-bottom: 12px;
}
</style>
"""


def esc(value: Any) -> str:
    """HTML- and Markdown-escape any dynamic text for safe HTML-block rendering."""
    escaped = html.escape(str(value if value is not None else ""), quote=True)
    return escaped.replace("*", "&#42;").replace("[", "&#91;").replace("]", "&#93;")


_ROLE_STYLE_BLOCKS = {
    role: f"<style>:root {{ --fm-role-accent: {color}; }}</style>"
    for role, color in ROLE_ACCENTS.items()
}
_DEFAULT_STYLE_BLOCK = "<style>:root { --fm-role-accent: #2563EB; }</style>"


def inject_css(role: Optional[str] = None) -> None:
    """Inject static dark-navy theme CSS and role accent variable."""
    role_block = _ROLE_STYLE_BLOCKS.get(role or "", _DEFAULT_STYLE_BLOCK)
    st.markdown(role_block + _STATIC_CSS, unsafe_allow_html=True)


def chip(text: Any, kind: str = "neutral") -> str:
    """Return an HTML-escaped status chip span."""
    safe_kind = kind if kind in _CHIP_KINDS else "neutral"
    return f'<span class="fm-chip fm-chip-{safe_kind}">{esc(text)}</span>'


def card(label: Any, value: Any, caption: Any = "", *, accent: str = "neutral") -> None:
    """Render a dark-navy metric card tile with escaped label, value, and caption."""
    safe_accent = accent if accent in _ACCENT_KINDS else "neutral"
    cap_html = f'<div class="fm-card-caption">{esc(caption)}</div>' if str(caption or "").strip() else ""
    st.markdown(
        f'<div class="fm-card fm-card-{safe_accent}">'
        f'<div class="fm-card-label">{esc(label)}</div>'
        f'<div class="fm-card-value">{esc(value)}</div>'
        f"{cap_html}"
        f"</div>",
        unsafe_allow_html=True,
    )


def section_header(text: Any, *, right_text: Any = "") -> None:
    """Render a monospace uppercase section header with escaped text."""
    right_html = f"<span>{esc(right_text)}</span>" if str(right_text or "").strip() else ""
    st.markdown(
        f'<div class="fm-section-hdr"><span>{esc(text)}</span>{right_html}</div>',
        unsafe_allow_html=True,
    )


def status_strip(
    *,
    username: str,
    role: str,
    store_name: Optional[str] = None,
    llm_mode: Optional[str] = None,
    schema_version: Any = 1,
) -> None:
    """Render the top status strip using only real runtime values."""
    if store_name is None:
        raw_store = os.getenv("FACTORY_MEMORY_STORAGE", "").strip()
        store_name = Path(raw_store).name if raw_store else "n400 portal store"
    if llm_mode is None:
        llm_mode = "FAKE LLM" if os.getenv("FACTORY_FAKE_LLM") == "1" else "REAL LLM"

    role_kind = role.lower() if role.lower() in _CHIP_KINDS else "neutral"
    llm_kind = "warning" if llm_mode == "FAKE LLM" else "success"
    st.markdown(
        '<div class="fm-status-strip">'
        '<div class="fm-status-group">'
        f'<span>USER: <strong>{esc(username)}</strong></span>'
        f'{chip(role, role_kind)}'
        f'<span>STORE: <strong>{esc(store_name)}</strong></span>'
        '</div>'
        '<div class="fm-status-group">'
        f'{chip(llm_mode, llm_kind)}'
        f'<span>SCHEMA: <strong>v{esc(schema_version)}</strong></span>'
        '</div>'
        '</div>',
        unsafe_allow_html=True,
    )
