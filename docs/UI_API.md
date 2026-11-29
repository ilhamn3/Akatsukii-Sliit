# Factory Memory — UI / Service Public API (`project/core/api.py`)

This module provides the stable public entry point for the Streamlit UI (WP6) and integration demos. It wraps the real LangGraph Pipeline B (`build_graph("B")`) and the K4 `ReviewQueue` with process-cached store/embedder instances.

---

## 1. Pipeline B Assistance Entry Point

### `run_query(query, machine_type=None, machine_id=None, worker_id="ui-user") -> dict`

Executes Pipeline B (`DiagnosticAgent -> RetrievalNode -> OrchestratorPlan -> SafetyAgent -> [OrchestratorRevise] -> OrchestratorFinalize`) and returns a JSON-serializable dictionary.

- **Never returns a fake answer** when the LLM or KnowledgeStore is unavailable; instead sets `error = {"type": "...", "message": "..."}` and `final_answer = None`.
- **Return Schema**:
  - `final_answer`: `FinalAnswer` dict (or `None` on fatal error)
  - `evidence`: list of `{evidence_id, episode_id, snippet, similarity_score}`
  - `trace_id`: correlation trace ID (e.g. `"TR-363DBBA0"`)
  - `trace_events`: list of audit trace records from `logs/audit_trace.jsonl` matching `trace_id`
  - `refusal`: refusal string if `SR-X05` triggered, else `None`
  - `escalation_ticket_id`: ticket ID in `logs/escalations.jsonl` if `escalated=True`, else `None`
  - `clarification_needed`: `bool`
  - `clarification_question`: `str | None`
  - `flags`: `{"fake_llm": bool, "stub": bool, "llm_check": str}`
  - `error`: `{"type": str, "message": str} | None`

### Real Output Example (`TR-363DBBA0`)

```json
{
  "final_answer": {
    "machine_type": "CNC Lathe",
    "symptoms": [
      "Spindle is running hot and throwing alarm ALM-410"
    ],
    "diagnosed_cause": "clogged filter in the spindle chiller circuit",
    "steps": [],
    "safety_warnings": [
      "SAFETY AMENDMENT: PROCEDURAL AMENDMENT REQUIRED: LLM: The proposed maintenance procedure describes servicing a coolant chiller rather than addressing the actual diagnosed fault of spindle bearing lubrication failure. Executing these steps will not resolve the bearing issue and may lead to prolonged equipment downtime or catastrophic spindle failure.",
      "Revise the procedure to address the actual diagnosed fault: spindle bearing lubrication failure/grease degradation.",
      "Ensure LOTO covers pneumatic and hydraulic energy sources in addition to electrical isolation if applicable to the spindle lubrication system.",
      "Include steps for safely accessing the spindle housing, inspecting bearings, purging old grease, and applying approved high-temperature spindle grease."
    ],
    "failed_attempts_to_avoid": [],
    "abstained": true,
    "escalated": true,
    "abstention_reason": "Safety verification did not approve the candidate procedure.",
    "refusal": null,
    "alternative_hypotheses": [
      {
        "rank": 1,
        "fault": "Spindle bearing lubrication failure or grease degradation",
        "subsystem": "Spindle Bearing Assembly",
        "confidence": 0.85,
        "rationale": "Excessive friction due to insufficient lubrication or bearing wear commonly leads to high spindle temperatures and correlates with thermal overload alarm ALM-410."
      },
      {
        "rank": 2,
        "fault": "Spindle chiller cooling loop blockage or coolant pump failure",
        "subsystem": "Spindle Thermal Control Unit",
        "confidence": 0.75,
        "rationale": "Inadequate coolant flow or pump malfunction prevents proper heat dissipation from the spindle cartridge, resulting in rapid thermal rise and drive protection trips."
      },
      {
        "rank": 3,
        "fault": "Spindle motor encoder feedback drift or thermal sensor fault",
        "subsystem": "Spindle Drive and Feedback",
        "confidence": 0.6,
        "rationale": "A failing thermal sensor or motor feedback issue can falsely trigger an overheat protection alarm (ALM-410) even if mechanical temperatures are within normal operating limits."
      }
    ],
    "escalation_ticket_id": "ESC-363DBBA0",
    "trace_id": "TR-363DBBA0"
  },
  "evidence": [
    {
      "evidence_id": "EV-CNC-0027",
      "episode_id": "EP-0027",
      "snippet": "Verified repair EP-0027 on cnc_lathe (asset LATHE-03).\nSymptoms: spindle housing too hot to touch; thermal alarm after about two hours running; slight whine from the spindle; alarm ALM-410.\nRoot cause: clogged filter in the spindle chiller ",
      "similarity_score": 0.90971
    },
    {
      "evidence_id": "EV-CNC-0089",
      "episode_id": "EP-0089",
      "snippet": "Verified repair EP-0089 on cnc_lathe (asset LATHE-01).\nSymptoms: spindle housing too hot to touch; thermal alarm after about two hours running; slight whine from the spindle; alarm ALM-410.\nRoot cause: clogged filter in the spindle chiller ",
      "similarity_score": 0.90971
    },
    {
      "evidence_id": "EV-CNC-0134",
      "episode_id": "EP-0134",
      "snippet": "Verified repair EP-0134 on cnc_lathe (asset LATHE-02).\nSymptoms: spindle housing too hot to touch; thermal alarm after about two hours running; slight whine from the spindle; alarm ALM-410.\nRoot cause: clogged filter in the spindle chiller ",
      "similarity_score": 0.90971
    }
  ],
  "trace_id": "TR-363DBBA0",
  "trace_events": [
    {
      "ts": "2026-11-26T01:48:32.906605+00:00",
      "trace_id": "TR-363DBBA0",
      "session_id": "SES-8F83D126",
      "agent": "DiagnosticAgent",
      "stub": false,
      "event": "AGENT_START"
    }
  ],
  "refusal": null,
  "escalation_ticket_id": "ESC-363DBBA0",
  "clarification_needed": false,
  "clarification_question": null,
  "flags": {
    "fake_llm": false,
    "stub": false,
    "llm_check": "performed"
  },
  "error": null
}
```

---

## 2. Review Queue Helpers (HITL Checkpoint 1)

All helpers wrap `project.store.review_queue.ReviewQueue` and `KnowledgeStore`:

- `list_pending_reviews(*, limit=100, queue_db_path=None, store_db_path=None) -> list[dict]`
  Returns pending `ReviewItem` dicts ordered by priority (`low_confidence` first) then creation time.
- `approve_review_item(item_id, *, reviewer, corrections=None, note=None, trace_id=None, queue_db_path=None, store_db_path=None) -> dict`
  Approves a pending item as `reviewer`, runs `verify()`, publishes via `GraphAgent (A4)` into `KnowledgeStore`, and returns the `VerifiedEpisode` dict.
- `reject_review_item(item_id, *, reviewer, reason, trace_id=None, queue_db_path=None, store_db_path=None) -> dict`
  Marks a pending item as `rejected` with `reviewer` and `reason`, returning the updated `ReviewItem` dict.

---

## 3. Portal services: knowledge and issues (`project/portal/services/`)

Portal pages call these services; they never import the store or the review queue (enforced by
`tests/portal/test_no_direct_store_imports.py`). Every function takes the signed-in `Principal`
and checks a permission from `project/portal/rbac.py` first.

### `knowledge.py` (read-only, permission `knowledge:view`)

- `search(principal, query=None, *, machine=None, asset=None, verified_after=None, verified_before=None, text=None, badge=None, limit=20, store=None) -> list[dict]`
  With `query`, ranks records by symptom similarity (`KnowledgeStore.search_symptoms`; a similarity, not a confidence). Without it, lists records newest first. Filters run in memory: machine type, asset ID, verification date range, a phrase in the root cause or fix steps, and `badge`. No category filter.
- `by_machine(principal, machine, *, store=None) -> list[dict]`
- `record_detail(principal, episode_id, *, store=None) -> dict | None`: the record plus provenance (capture ID, source type and SHA-256, extraction model, prompt version, evidence spans, `reviewer_supplied_fields`, entity links).
- `provenance_badge(verified_by) -> {"badge", "reviewer", "verified_by"}`: `"seeded synthetic"` when `verified_by` starts with "synthetic", otherwise `"reviewer-approved"` with the reviewer's name.
- Uses the same `KnowledgeStore()` the chat answers from, opened once per process; `store=` lets tests inject one. Nothing is written to the store.

### `issues.py` (tables `issue_reports`, `escalation_status` in `portal.sqlite3`)

- `report_issue(conn, principal, trace_id, kind, text) -> int` (`issue:report`): `kind` is `"incorrect"` or `"unsafe"`; `text` must not be empty. The trace must be in the reporter's **own** `chat_log`; the report stores a snapshot of that answer (final answer with steps and safety warnings, evidence, refusal, escalation ticket ID, flags, query, machine).
- `my_reports(conn, principal, *, limit=100)` (`issue:report`): the Worker's reports with status and the reviewer's reason.
- `triage_list(conn, principal, *, status="open", limit=200)` (`issue:triage`): unsafe-instruction reports first, then oldest first; `status=None` for all.
- `resolve(conn, principal, report_id, reason)` / `dismiss(...)` (`issue:triage`): a non-empty reason is required (also enforced by a `CHECK` constraint); only open reports can be closed.
- `read_escalations(log_path=None)`: parses `logs/escalations.jsonl` read-only; malformed lines are skipped.
- `list_escalations(conn, principal, *, log_path=None)` (`issue:triage`): tickets with the Reviewer decision joined in; open first, newest first.
- `set_escalation_status(conn, principal, *, ticket_id, trace_id, ticket_timestamp, status, reason, log_path=None)` (`issue:triage`): `status` is `"acknowledged"`, `"resolved"` or `"dismissed"`; reason required; the ticket must exist in the log. Keyed on ticket ID + trace ID + timestamp, because ticket IDs repeat.
- Every write goes through `project.portal.db.audit()`. None of these tables is read by retrieval, the KnowledgeStore or the benchmark.

---

## 4. Portal Foundation, Chat & Admin Services (`project/portal/`)

All portal services accept `(conn, principal, ...)` (or `(principal, ...)` for read-only store/trace services), enforce `project.portal.rbac.require(principal, <permission>)` on entry, and log state changes via `project.portal.db.audit()`.

### Foundation (`storage.py`, `db.py`, `auth.py`, `rbac.py`)

- `storage.py`: `validate_portal_storage_root(...)` and `validate_portal_knowledge_store(...)` enforce isolated `PORTAL_STORAGE_ROOT` and `FACTORY_MEMORY_STORAGE` directories and raise `StorageGuardError` if either is unset or overlaps `.local-data/store`, `FACTORY_MEMORY_BENCHMARK_STORE`, `.factory_memory`, or each other; `assert_knowledge_path_allowed(path)` also refuses any `.local-data/store` folder outside the repository (used by the review service before it writes).
- `db.py`: `get_portal_db(...)` opens `portal.sqlite3` with `PRAGMA foreign_keys = ON`, `WAL`, and `busy_timeout = 5000`; `ensure_schema(conn)` initializes `schema_version`, `portal_audit`, and all service tables; `audit(conn, principal, action, target, details)` records portal events.
- `auth.py`: `create_user`, `login(...) -> Principal`, `refresh_principal(conn, principal)` (the account as it is now; `None` if deactivated; `app.py` calls it every run), `deactivate_user` (demo-grade `scrypt` hashes, lockout counters, last-admin protection).
- `rbac.py`: `ROLE_PERMISSIONS`, `has_permission(principal, permission)`, `require(principal, permission)`. Three fixed roles: `Worker`, `Reviewer`, `Admin` (`Admin` has no `review:*` permissions).

### Worker & Admin Services (`project/portal/services/`)

- `chat_log.py`: `log_chat(conn, principal, *, trace_id, query, machine_id=None, asset_id=None, result=None)` (`chat:ask`), `list_for_user(conn, principal, *, limit=50)` (`chat:ask`).
- `feedback.py`: `submit_feedback(conn, principal, *, trace_id, helpful=None, repair_outcome=None, note=None)` (`feedback:submit`; verifies `trace_id` belongs to `principal.user_id` in `chat_log`; never read by retrieval).
- `dashboard.py`: `worker_dashboard(conn, principal)` (`chat:ask`).
- `users.py`: `list_users`, `create_user` (min 8-char password), `assign_role`, `deactivate_user`, `activate_user`, `reset_password` (`admin:users`; blocks demoting/deactivating the last active `Admin`).
- `monitoring.py`: `get_monitoring_stats(principal, *, log_path=None, ui_trace_ids=None)` (`admin:monitor`; cached trace stats, filtering out test/eval/stub/fake-LLM rows; with `ui_trace_ids=portal_trace_ids(conn)` only runs in the chat log count, since Pipeline B trace IDs carry no source prefix). Reads the trace's `output_digest`.
- `admin_stats.py`: `get_admin_dashboard(conn, principal, ...)` and `run_consistency_check(principal, ...)` (`admin:dashboard`, read-only), `list_audit_log(conn, principal, ...)` (`admin:audit`), `get_settings_info(principal)` (`admin:settings`, non-secret metadata only: model from `LLM_PROVIDER` / `GEMINI_MODEL`, config thresholds). The consistency check reports approved items missing from the store and store episodes whose queue item is not approved.

### Submissions & Review Services (`submissions.py`, `review.py`)

#### `submissions.py` (table `submissions` in `portal.sqlite3`)

Signatures are `fn(conn, principal, ...)`; `queue=` / `store=` let tests inject a ReviewQueue and KnowledgeStore (default: the ones under `FACTORY_MEMORY_STORAGE`, refused if that is the benchmark store or `.factory_memory`).

- `submit(conn, principal, form, *, previous_submission_id=None, queue=None, store=None, llm_client=None) -> dict` (`submission:create`): runs A2 then A3 now (one LLM call; with `FACTORY_FAKE_LLM=1` a canned offline extraction of the structured fields, marked `offline_fixture_output`). Returns `{id, queue_item_id, extraction_status, extraction_error, status}`. A failed extraction is kept with its reason; an identical resubmission by the same user is refused.
- `resubmit(conn, principal, old_id, form, **kw)` (`submission:create`): only your own rejected or failed submission, once.
- `status_of(conn, submission_id, *, queue=None) -> str`: `"pending_review"`, `"approved"`, `"rejected"`, `"extraction_failed"`, or **`"extracting"`** (A2/A3 still running for it). Computed from the queue, never stored.
- `my_submissions(conn, principal, *, queue=None) -> list[dict]` (`submission:view_own`): display status (`extracting`, `extraction_failed`, `pending`, `under_review`, `approved`, `rejected`, `resubmitted`), reviewer, decision note, corrected fields, published episode, `unseen`.
- `unseen_decisions(...)`, `mark_seen(conn, principal)`: "new decision" notices from a `submissions_seen` row in `portal_audit` (no notifications table).
- Form fields (`project/portal/text_capture.py`): `machine_type` (required; one of the five catalogue machines), `asset_id`, `symptoms`, `root_cause`, `steps`, `tools`, `parts`, `failed_attempts` (`[{action, outcome, why_failed}]`), `safety_precautions`, `outcome`, `notes`, `source_trace_id`. List fields take a list or one entry per line.

#### `review.py` (table `claims` in `portal.sqlite3`)

- `list_queue(conn, principal, *, status="pending", priority=None, machine=None, claimed="any", search=None, sort="priority", limit=200)` (`review:view`); `item_detail(conn, principal, item_id)` (`review:view`).
- `claim(conn, principal, item_id)` / `release(conn, principal, item_id)` (`review:claim`): one open claim per item; you cannot claim your own submission.
- `approve_with_corrections(conn, principal, item_id, corrections=None, *, note=None)` (`review:approve`) and `reject(conn, principal, item_id, reason)` (`review:reject`): need your own open claim, never on your own submission; go through the unchanged `ReviewQueue.approve` / `reject`; `verified_by` is the signed-in username.
- `corrections_from_edits(item_json, edits)`, `unresolved_blocking(item_json, corrections)`: the full-field editor's corrections and the blocking issues they leave.
- `history(conn, principal, *, item_id=None, actor=None, action=None)` (`review:view`): queue events plus claims; `dashboard(conn, principal)` (`review:view`); `workload(conn, principal=None) -> [{reviewer, open_claims, completed_decisions}]` (Admin Users & Roles; `completed_decisions` is `None` if the queue cannot be opened).
