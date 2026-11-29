"""Security and rendering tests for project.ui.theme."""

from __future__ import annotations

from unittest.mock import patch

from project.ui import theme


def test_chip_escapes_html_and_markdown():
    for payload in ("<script>alert(1)</script>", "**x**", "[a](http://b)"):
        out = theme.chip(payload, "worker")
        assert payload not in out
        assert "<script>" not in out


def test_card_and_section_header_escape_dynamic_values():
    captured: list[str] = []
    with patch("project.ui.theme.st.markdown", side_effect=lambda s, **kw: captured.append(s)):
        theme.card("<script>1</script>", "**x**", "[a](http://b)", accent="invalid")
        theme.section_header("<script>hdr</script>", right_text="<img src=x>")
        theme.status_strip(
            username="<script>u</script>",
            role="Worker",
            store_name="portal-store",
            llm_mode="FAKE LLM",
            schema_version=1,
        )

    joined = "\n".join(captured)
    assert "<script>" not in joined
    assert "<img " not in joined
    assert "&lt;script&gt;1&lt;/script&gt;" in joined
    assert "&lt;script&gt;hdr&lt;/script&gt;" in joined
    assert "&lt;script&gt;u&lt;/script&gt;" in joined
    assert "fm-card-neutral" in joined
