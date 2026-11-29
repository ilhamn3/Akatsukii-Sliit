"""Headless AppTest tests for Knowledge Search, Approved Knowledge, My Reports, Issues & Escalations."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from project.portal.auth import Principal, create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.services import chat_log, issues, knowledge
from project.store.knowledge_store import KnowledgeStore
from project.store.models import VerifiedEpisode

PAGES = Path(__file__).resolve().parents[2] / "project" / "ui" / "pages"
FIXTURE = Path(__file__).parents[1] / "fixtures" / "store" / "verified_episodes.json"
NASTY = "**bold** <b>html</b> [link](http://x)"


class TinyEmbedder:
    model_id = "test-only-tiny-v1"
    dimension = 3

    def encode(self, texts):
        return np.array([[float("belt" in t.lower()), float("heat" in t.lower()), 0.1] for t in texts],
                        dtype=np.float32)


def texts(app) -> str:
    return "\n".join(t.value for t in app.text)


def markdown(app) -> str:
    return "\n".join(m.value for m in app.markdown)


@pytest.fixture
def portal(tmp_path, monkeypatch):
    root = tmp_path / "portal-demo"
    monkeypatch.setenv("PORTAL_STORAGE_ROOT", str(root))
    from project.core.trace import TraceLogger
    monkeypatch.setattr(TraceLogger, "_instance", TraceLogger(str(tmp_path / "trace.jsonl")))
    conn = get_portal_db(storage_root=root)
    ensure_schema(conn)
    users = {"w": create_user(conn, "w1", "pw-w", "Worker"), "r": create_user(conn, "r1", "pw-r", "Reviewer"),
             "a": create_user(conn, "a1", "pw-a", "Admin")}
    # small real store: two seeded fixtures plus one reviewer-approved record with nasty text
    ks = KnowledgeStore(db_path=tmp_path / "store" / "repairs.sqlite3", embedder=TinyEmbedder())
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for e in raw:
        ks.put_verified(VerifiedEpisode.model_validate(e), trace_id="TR-TEST-SEED")
    ap = json.loads(json.dumps(raw[0]))
    ap.update(episode_id="APPROVED-02", verified_by="r1", verified_at="2026-11-30T09:00:00Z")
    ap["record"].update(evidence_id="EV-APPROVED-02", root_cause=f"Belt slip: {NASTY}")
    ap["provenance"]["reviewer_supplied_fields"] = ["root_cause"]
    ks.put_verified(VerifiedEpisode.model_validate(ap), trace_id="TR-TEST-APPROVE")
    monkeypatch.setattr(knowledge, "_STORE", ks)
    # a chat answer for the Worker to report
    chat_log.log_chat(conn, users["w"], trace_id="TR-CHAT-1", query="Belt slipping", machine_id="conveyor_line",
                      result={"final_answer": {"diagnosed_cause": "worn belt", "safety_warnings": ["Lock out"],
                                               "steps": [{"step_number": 1, "instruction": "Stop the line"}]},
                              "evidence": [{"episode_id": "SYN-CONVEYOR-01"}]})
    log = tmp_path / "escalations.jsonl"
    t = {"ticket_id": "ESC-01", "trace_id": "TR-V", "query": "Ram creeping", "machine": "Hydraulic Press",
         "reasons": ["Missing safety block (SR-H03)"], "rule_ids": ["SR-H03"]}
    log.write_text("\n".join(json.dumps({**t, "timestamp": ts}) for ts in
                             ("2026-11-26T13:18:34+00:00", "2026-11-26T19:29:57+00:00")) + "\n", encoding="utf-8")
    monkeypatch.setattr(issues, "ESCALATIONS_LOG_PATH", log)
    yield conn, users
    conn.close()


def page(name, principal):
    app = AppTest.from_file(str(PAGES / name), default_timeout=30)
    if principal is not None:
        app.session_state["principal"] = principal
    return app.run()


@pytest.mark.parametrize("name,allowed,denied", [
    ("8_Knowledge_Search.py", "w", None),
    ("9_Approved_Knowledge.py", "r", "w"),
    ("10_My_Reports.py", "w", "r"),
    ("11_Issues_Escalations.py", "r", "w"),
])
def test_role_access(portal, name, allowed, denied):
    _, u = portal
    assert not page(name, u[allowed]).error
    for who in ([u[denied]] if denied else []) + [None]:
        app = page(name, who)
        assert app.error, f"{name} should refuse {who}"


def test_knowledge_search_badges_and_escaping(portal):
    _, u = portal
    app = page("8_Knowledge_Search.py", u["w"])
    app.text_input(key="ks_query").set_value("belt slipping")
    app.button[0].click().run()          # the form's Search button
    shown = texts(app)
    assert "APPROVED-02" in shown and "SYN-CONVEYOR-01" in shown
    assert "Approved by: r1" in shown
    assert any("Seeded synthetic" in i.value for i in app.info)
    assert NASTY in shown and NASTY not in markdown(app)       # user text only via st.text


def test_approved_knowledge_defaults_to_approved_and_shows_provenance(portal):
    _, u = portal
    app = page("9_Approved_Knowledge.py", u["r"])
    shown = texts(app)
    assert "APPROVED-02" in shown and "SYN-CONVEYOR-01" not in shown
    next(b for b in app.button if b.label == "Details").click().run()
    shown = texts(app)
    assert "Reviewer-corrected fields: root_cause" in shown and "Source SHA-256" in shown


def test_my_reports_send_and_follow(portal):
    conn, u = portal
    app = page("10_My_Reports.py", u["w"])
    app.radio[0].set_value("unsafe")
    app.text_area[0].set_value(NASTY)
    next(b for b in app.button if b.label == "Send report").click().run()
    assert any("Report sent" in s.value for s in app.success)
    assert NASTY in texts(app) and NASTY not in markdown(app)
    assert issues.my_reports(conn, u["w"])[0]["kind"] == "unsafe"


def test_issues_page_unsafe_first_reason_required_then_resolve(portal):
    conn, u = portal
    a = issues.report_issue(conn, u["w"], "TR-CHAT-1", "incorrect", "wrong cause")
    b = issues.report_issue(conn, u["w"], "TR-CHAT-1", "unsafe", NASTY)
    app = page("11_Issues_Escalations.py", u["r"])
    shown = texts(app)
    assert shown.index(f"#{b} ") < shown.index(f"#{a} ")          # unsafe first
    assert "Diagnosis given: worn belt" in shown and "- Lock out" in shown   # answer snapshot
    assert NASTY in shown and NASTY not in markdown(app)
    app.button(key=f"ie_resolve_{b}").click().run()               # no reason typed
    assert any("reason is required" in e.value.lower() for e in app.error)
    assert issues.triage_list(conn, u["r"])[0]["status"] == "open"
    app.text_input(key=f"ie_reason_{b}").set_value("Lockout step added")
    app.button(key=f"ie_resolve_{b}").click().run()
    assert [r["id"] for r in issues.triage_list(conn, u["r"])] == [a]


def test_escalation_tab_keys_each_occurrence(portal):
    conn, u = portal
    app = page("11_Issues_Escalations.py", u["r"])
    assert texts(app).count("ESC-01 | trace TR-V") == 2
    app.button(key="esc_save_0").click().run()                     # no reason
    assert any("reason is required" in e.value.lower() for e in app.error)
    app.text_input(key="esc_reason_0").set_value("Ram blocked, rule added")
    app.button(key="esc_save_0").click().run()
    statuses = [t["status"] for t in issues.list_escalations(conn, u["r"])]
    assert sorted(statuses) == ["acknowledged", "open"]
