"""Tests for project.portal.services.issues (issue reports and escalation status)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from project.portal.auth import create_user
from project.portal.db import ensure_schema, get_portal_db
from project.portal.rbac import AuthorizationError
from project.portal.services import issues
from project.portal.services.chat_log import log_chat

RESULT = {
    "final_answer": {"diagnosed_cause": "clogged chiller filter", "steps": [{"step_number": 1,
                     "instruction": "Lock out the lathe", "evidence_ids": ["EV-CNC-0134-S1"]}],
                     "safety_warnings": ["Isolate and lock out before opening the chiller"]},
    "evidence": [{"evidence_id": "EV-CNC-0134-S1", "episode_id": "EP-0134", "snippet": "...",
                  "verified_by": "synthetic-generator (not human-reviewed)"}],
    "refusal": None, "escalation_ticket_id": None, "flags": {"fake_llm": True},
    "trace_events": [{"big": "x" * 50}],
}


@pytest.fixture
def portal(tmp_path: Path):
    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    ensure_schema(conn)
    users = {
        "w1": create_user(conn, "w1", "pw-1", "Worker"),
        "w2": create_user(conn, "w2", "pw-2", "Worker"),
        "rev": create_user(conn, "r1", "pw-3", "Reviewer"),
        "adm": create_user(conn, "a1", "pw-4", "Admin"),
    }
    log_chat(conn, users["w1"], trace_id="TR-1", query="Spindle hot", machine_id="cnc_lathe", result=RESULT)
    log_chat(conn, users["w1"], trace_id="TR-2", query="Press slow", machine_id="hydraulic_press", result={})
    log_chat(conn, users["w2"], trace_id="TR-9", query="Belt drift", machine_id="conveyor_line", result={})
    yield conn, users
    conn.close()


def test_tables_created_by_ensure_schema(portal):
    conn, _ = portal
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"issue_reports", "escalation_status"} <= names
    for table in ("issue_reports", "escalation_status"):
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        assert "created_at" in cols
        fks = {r[2] for r in conn.execute(f"PRAGMA foreign_key_list({table})")}
        assert fks <= {"users"}


def test_report_stores_answer_snapshot_shown_to_reviewer(portal):
    conn, u = portal
    rid = issues.report_issue(conn, u["w1"], trace_id="TR-1", kind="incorrect", text="  Wrong cause  ")
    row = issues.triage_list(conn, u["rev"])[0]
    assert row["id"] == rid and row["text"] == "Wrong cause" and row["reporter_username"] == "w1"
    snap = row["answer_snapshot"]
    assert snap["final_answer"]["diagnosed_cause"] == "clogged chiller filter"
    assert snap["final_answer"]["safety_warnings"] == ["Isolate and lock out before opening the chiller"]
    assert snap["evidence"][0]["episode_id"] == "EP-0134"
    assert snap["query"] == "Spindle hot" and snap["machine_id"] == "cnc_lathe"
    assert "trace_events" not in snap


def test_chat_page_positional_call_works(portal):
    """chat_page.py calls report_fn(conn, principal, trace_id, "incorrect", query_text)."""
    conn, u = portal
    rid = issues.report_issue(conn, u["w1"], "TR-1", "incorrect", "Spindle hot")
    assert issues.my_reports(conn, u["w1"])[0]["id"] == rid


def test_worker_can_only_report_own_answers(portal):
    conn, u = portal
    with pytest.raises(ValueError):
        issues.report_issue(conn, u["w1"], trace_id="TR-9", kind="unsafe", text="not mine")
    with pytest.raises(ValueError):
        issues.report_issue(conn, u["w1"], trace_id="TR-404", kind="unsafe", text="no such run")


@pytest.mark.parametrize("kind,text", [("other", "x"), ("unsafe", ""), ("unsafe", "   ")])
def test_report_validates_kind_and_text(portal, kind, text):
    conn, u = portal
    with pytest.raises(ValueError):
        issues.report_issue(conn, u["w1"], trace_id="TR-1", kind=kind, text=text)


def test_permissions(portal):
    conn, u = portal
    for who in (u["rev"], u["adm"], None):
        with pytest.raises(AuthorizationError):
            issues.report_issue(conn, who, trace_id="TR-1", kind="unsafe", text="x")
    rid = issues.report_issue(conn, u["w1"], trace_id="TR-1", kind="unsafe", text="x")
    for who in (u["w1"], u["adm"], None):
        with pytest.raises(AuthorizationError):
            issues.triage_list(conn, who)
        with pytest.raises(AuthorizationError):
            issues.resolve(conn, who, rid, "fine")
        with pytest.raises(AuthorizationError):
            issues.list_escalations(conn, who, log_path=Path("missing.jsonl"))


def test_unsafe_reports_sort_first(portal):
    conn, u = portal
    a = issues.report_issue(conn, u["w1"], trace_id="TR-1", kind="incorrect", text="first, incorrect")
    b = issues.report_issue(conn, u["w1"], trace_id="TR-2", kind="unsafe", text="second, unsafe")
    c = issues.report_issue(conn, u["w2"], trace_id="TR-9", kind="unsafe", text="third, unsafe")
    assert [r["id"] for r in issues.triage_list(conn, u["rev"])] == [b, c, a]


@pytest.mark.parametrize("reason", ["", "   ", None])
def test_resolve_or_dismiss_without_reason_is_rejected(portal, reason):
    conn, u = portal
    rid = issues.report_issue(conn, u["w1"], trace_id="TR-1", kind="unsafe", text="x")
    with pytest.raises(ValueError):
        issues.resolve(conn, u["rev"], rid, reason)
    with pytest.raises(ValueError):
        issues.dismiss(conn, u["rev"], rid, reason)
    assert issues.triage_list(conn, u["rev"])[0]["status"] == "open"


def test_db_check_also_requires_a_reason(portal):
    conn, u = portal
    rid = issues.report_issue(conn, u["w1"], trace_id="TR-1", kind="unsafe", text="x")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE issue_reports SET status = 'resolved' WHERE id = ?", (rid,))


def test_resolve_dismiss_flow_and_worker_sees_outcome(portal):
    conn, u = portal
    a = issues.report_issue(conn, u["w1"], trace_id="TR-1", kind="unsafe", text="x")
    b = issues.report_issue(conn, u["w1"], trace_id="TR-2", kind="incorrect", text="y")
    issues.resolve(conn, u["rev"], a, "Safety step added to the record")
    issues.dismiss(conn, u["rev"], b, "Answer matches the gold repair")
    with pytest.raises(ValueError):
        issues.resolve(conn, u["rev"], a, "again")
    assert issues.triage_list(conn, u["rev"]) == []
    mine = {r["id"]: r for r in issues.my_reports(conn, u["w1"])}
    assert (mine[a]["status"], mine[a]["resolution_reason"]) == ("resolved", "Safety step added to the record")
    assert mine[b]["status"] == "dismissed" and mine[b]["resolved_by"] == u["rev"].user_id
    assert issues.my_reports(conn, u["w2"]) == []
    actions = [r[0] for r in conn.execute("SELECT action FROM portal_audit ORDER BY id")]
    assert {"report_issue", "resolve_issue", "dismiss_issue"} <= set(actions)


def _write_log(path: Path, records, extra_lines=()):
    path.write_text("\n".join([json.dumps(r) for r in records] + list(extra_lines)) + "\n", encoding="utf-8")


def test_escalations_keyed_on_ticket_trace_and_timestamp(portal, tmp_path):
    conn, u = portal
    log = tmp_path / "escalations.jsonl"
    t1 = {"ticket_id": "ESC-01", "trace_id": "TR-A", "query": "q", "machine": "m", "reasons": ["r"],
          "rule_ids": ["SR-H03"], "timestamp": "2026-11-26T13:18:34+00:00"}
    t2 = {**t1, "timestamp": "2026-11-26T19:29:57+00:00"}          # same ticket id, second occurrence
    _write_log(log, [t1, t2], extra_lines=["not json", '{"ticket_id": "ESC-02"}'])
    before = hashlib.sha256(log.read_bytes()).hexdigest()

    rows = issues.list_escalations(conn, u["rev"], log_path=log)
    assert len(rows) == 2 and {r["status"] for r in rows} == {"open"}

    issues.set_escalation_status(conn, u["rev"], ticket_id="ESC-01", trace_id="TR-A",
                                 ticket_timestamp=t1["timestamp"], status="resolved",
                                 reason="Ram blocked and SR-H03 step added", log_path=log)
    rows = {r["timestamp"]: r for r in issues.list_escalations(conn, u["rev"], log_path=log)}
    assert rows[t1["timestamp"]]["status"] == "resolved"
    assert rows[t1["timestamp"]]["decided_by_username"] == "r1"
    assert rows[t2["timestamp"]]["status"] == "open"            # the other occurrence is untouched
    assert issues.list_escalations(conn, u["rev"], log_path=log)[0]["status"] == "open"   # open first

    # updating the same occurrence replaces the decision, it does not add a row
    issues.set_escalation_status(conn, u["rev"], ticket_id="ESC-01", trace_id="TR-A",
                                 ticket_timestamp=t1["timestamp"], status="dismissed",
                                 reason="Duplicate of an earlier ticket", log_path=log)
    assert conn.execute("SELECT COUNT(*) FROM escalation_status").fetchone()[0] == 1
    assert hashlib.sha256(log.read_bytes()).hexdigest() == before          # A8's log never written


@pytest.mark.parametrize("status,reason,ticket", [
    ("resolved", "", "ESC-01"), ("resolved", "  ", "ESC-01"),
    ("closed", "ok", "ESC-01"), ("resolved", "ok", "ESC-99"),
])
def test_escalation_decision_validation(portal, tmp_path, status, reason, ticket):
    conn, u = portal
    log = tmp_path / "escalations.jsonl"
    _write_log(log, [{"ticket_id": "ESC-01", "trace_id": "TR-A", "timestamp": "2026-11-26T13:18:34+00:00"}])
    with pytest.raises(ValueError):
        issues.set_escalation_status(conn, u["rev"], ticket_id=ticket, trace_id="TR-A",
                                     ticket_timestamp="2026-11-26T13:18:34+00:00", status=status,
                                     reason=reason, log_path=log)


def test_missing_escalation_log_is_empty(portal, tmp_path):
    conn, u = portal
    assert issues.list_escalations(conn, u["rev"], log_path=tmp_path / "none.jsonl") == []
