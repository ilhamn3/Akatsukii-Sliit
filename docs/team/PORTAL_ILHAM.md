# Factory Memory Portal: Ilham's Work Plan

**Your role:** Foundation, chat, admin (tech lead)

**Goal (team):** three separate stakeholder experiences (Worker, Reviewer, Admin) around the existing pipelines, built as real working features only. No UI-only pages, no hard-coded numbers. Anything not built is listed as "Planned" on a Roadmap page and in the docs.

**Read first:** the independent architecture review of the repository (28-29 Nov). The three plans (`PORTAL_ILHAM.md`, `PORTAL_KAVIBARATH.md`, `PORTAL_THARSHANTH.md`) share sections 0 to 2; the service interfaces in section 2 are the contract between them. Your own work is section 3.

---


## 0. Ground rules (everyone)

1. **Branch:** all work goes on `portal/<name>-<topic>` branches. Merge into one integration branch `portal/main`, **not into `main`**, until the MVP submission is tagged `v1.0`. After that, `portal/main` is merged into `main` by Ilham.
2. **Frozen files, never touch:** `a5_diagnostic.py`, `a7_safety.py`, `a8_orchestrator.py`, `core/api.py`, `core/config.yaml`, `prompts/diagnostic_v1.md`, `prompts/orchestrator_v1.md`, `safety_rules/*`. Everything below lives in `project/ui/` and new modules under `project/portal/`.
3. **Do not edit** `project/store/*`, `project/agents/*`, `project/core/*`, `project/benchmark/*`. Call them, do not change them. If you think one needs a change, ask Ilham first.
4. **Storage:** the portal runs on its own storage root (a copy of the n400 store, for example `.local-data/portal-demo`). It must **refuse to start** if the storage root is the benchmark store (`.local-data/store`). Ilham builds this guard first.
5. **New portal data** (users, submissions, claims, chat log, feedback, issue reports, escalation status, portal audit) goes in `portal.sqlite3` under the portal storage root. Never in the KnowledgeStore database, and never read by retrieval or the benchmark.
6. **Feedback, outcomes and issue reports never change retrieval.** Stored for review only. Say so in the docs.
7. **Authentication is demo-grade** (hashed passwords, three roles, one role per account). Say so in the UI and docs. No passwords, keys or tokens in Git. No passwords on screen in the demo video.
8. **Offline tests:** use the fake LLM. Do not spend Gemini or Groq quota on tests.
9. **Real data only:** every number on a dashboard is computed from the real databases and logs. Filter test, evaluation and fake-LLM rows out of trace statistics.
10. **Render safety:** user-written text goes through `st.text` or is escaped, never into markdown strings.
11. **Each PR:** tests for what it adds, update your work plan row, `python scripts/progress.py --write`, reviewer as in section 4.
12. **Label seeded knowledge honestly.** The 400 seeded episodes say `verified_by = "synthetic-generator (not human-reviewed)"`. Show a "seeded synthetic" or "reviewer-approved" badge on every record.
13. **Benchmark claims** cover machine-type queries only. Asset-scoped queries (`machine_id`) were not benchmarked; do not claim results for them.

---

## 1. The vertical slice comes first

Build **one working path** end to end before adding any other page:

> Worker submits a repair text → A2 extraction and A3 validation → Review Queue → Reviewer claims, corrects and approves → Worker asks a question and the answer cites the new record → Admin opens that run in the Trace Viewer.

Pages beyond this path are added only after the slice works from a clean start, with the fake LLM, in one scripted test (`tests/portal/test_vertical_slice.py`, owner Ilham, written first as a failing test).

---

## 2. Shared interfaces (agree these on day 1, then build against them)

Each service is a Python module with plain functions. Pages call services only; pages never import the store or the queue directly (a test enforces this).

| Module | Owner | Main functions |
|---|---|---|
| `project/portal/db.py` | Ilham | `get_portal_db()`, table creation for all portal tables |
| `project/portal/auth.py` | Ilham | `create_user`, `login(username, password) -> Principal`, `deactivate_user`, lockout |
| `project/portal/rbac.py` | Ilham | `ROLE_PERMISSIONS`, `require(principal, permission)` |
| `project/portal/text_capture.py` | Kavibarath | `text_to_capture(form: dict) -> CaptureResult` |
| `project/portal/services/submissions.py` | Kavibarath | `submit(conn, principal, form)`, `my_submissions(conn, principal)`, `resubmit(conn, principal, old_id, form)`, `status_of(conn, submission_id)` -> `pending_review` / `approved` / `rejected` / `extraction_failed` / `extracting` |
| `project/portal/services/review.py` | Kavibarath | `list_queue(conn, principal, ...)`, `claim(conn, principal, item_id)`, `release`, `approve_with_corrections(conn, principal, item_id, corrections)`, `reject(conn, principal, item_id, reason)`, `history(conn, principal)`, `workload(conn)` (open claims and completed decisions per reviewer, derived from claims and queue events, no extra table) (reuses `ReviewQueue.approve/reject/events`; adds claim and self-approval checks) |
| `project/portal/services/knowledge.py` | Tharshanth | `search(query, filters)`, `by_machine`, `record_detail(id)` with provenance badge |
| `project/portal/services/issues.py` | Tharshanth | `report_issue(principal, trace_id, kind, text)`, `my_reports`, `triage_list`, `resolve(reason)`, `dismiss(reason)`, escalation status keyed on (ticket id, trace id, timestamp) |
| `project/portal/services/feedback.py` | Ilham | `answer_feedback(principal, trace_id, helpful)`, `repair_outcome(principal, trace_id, outcome)` |
| `project/portal/services/chat_log.py` | Ilham | `log_answer(principal, trace_id, query, machine, result)`, `recent_chats(principal)` |
| `project/portal/services/monitoring.py` | Ilham | cached trace statistics, real UI runs only |
| `project/portal/services/users.py` | Ilham | create users, assign one role, activate or deactivate, reset passwords, reviewer workload view (from `review.workload()`); cannot deactivate or demote the last admin |

### Database ownership (`portal.sqlite3`)

One SQLite file under the portal storage root, never the KnowledgeStore or ReviewQueue files. **Ilham** owns `db.py`: the connection helper (foreign keys on, WAL mode, busy timeout), the schema-version table, and a startup step that calls every module's `ensure_schema(conn)`. **Each person owns the tables and the DDL of their own services**, in their own module, and does not edit another person's tables.

| Table | Owner | Created in | Notes |
|---|---|---|---|
| `users` | Ilham | `auth.py` | one role per user, `CHECK` on the three roles, scrypt hash, lockout counters |
| `chat_log` | Ilham | `services/chat_log.py` | trace ID, user, query, machine, result JSON (answer snapshot for issue reports) |
| `answer_feedback` | Ilham | `services/feedback.py` | helpful or not, repair outcome; never read by retrieval |
| `portal_audit` | Ilham | `db.py` | portal actions (login, role change, claim, approve, report, resolve); every service writes through one `audit(principal, action, target)` helper |
| `submissions` | Kavibarath | `services/submissions.py` | user, capture ID, source hash, queue item ID, link to earlier submission, form JSON, extraction status and error |
| `claims` | Kavibarath | `services/review.py` | queue item ID, reviewer, claimed and released times |
| `issue_reports` | Tharshanth | `services/issues.py` | trace ID, reporter, kind (incorrect or unsafe), text, status, resolution reason |
| `escalation_status` | Tharshanth | `services/issues.py` | key = ticket ID + trace ID + timestamp (ticket IDs in `escalations.jsonl` are not unique); status, reason |

Rules: no table is created outside `ensure_schema`; no migration of existing store or queue tables; submission status is **computed** from the queue plus `claims` and `submissions`, never stored a second time; foreign keys to `users(id)` only; every table has `created_at`. Day 1 task for all three: agree the column lists for your tables and send them to Ilham before coding, so `db.py` and the vertical-slice test can be written against them. The store and queue consistency check (Kavibarath) reads the store and queue files read-only.

The `Principal` object (user id, username, role) comes from `auth.login`. Kavibarath and Tharshanth build against a stub `Principal` until Ilham's login is on `portal/main`.

---

## 3. Your work: foundation, chat, admin (tech lead)

**Order of work**

1. **Day 1 (first):** `db.py`, storage-root guard, `auth.py` (scrypt, lockout, first admin from a command-line script, no default passwords), `rbac.py`, `app.py` login and role-based `st.navigation`. Failing vertical-slice test written.
2. Reviewer identity comes from the account: remove the free-text reviewer name from `1_Review_Queue.py` (hand over to Kavibarath's rework).
3. **Chat page changes** (`chat_page.py`): machine type and optional asset selection, `worker_id` passed to the pipeline, safety notes above the steps, hypothesis confidence labelled "model-estimated, uncalibrated" (similarity labelled as similarity), Helpful / Not helpful, Worked / Partly worked / Failed, Report incorrect answer (button hands over to `issues.report_issue`). A "Failed" outcome offers to start a pre-filled submission; it never queues anything automatically. Chat log with trace ID so history and issue snapshots work.
4. **Worker Dashboard:** recent chats, submission status counts, open reports, quick actions (data from the other services).
5. **Admin pages:** Dashboard (users by role, machines from `aliases.yaml` plus distinct assets, knowledge split into seeded and reviewer-approved, pending reviews, safety and agent headline numbers, recent portal activity), Users & Roles (create, assign one role, activate or deactivate, reset password, workload per reviewer; the last admin cannot be deactivated or demoted), Trace Viewer behind an admin check (existing page unchanged, plus real-vs-fake and UI-vs-test filters), Agent & Safety Monitor, Audit Log, Settings (read-only, no secrets), store and queue consistency check.
6. Role-permission tests, navigation tests, test that no page imports the store or queue directly.
7. Integration: merge the other branches into `portal/main`, final screenshots with Tharshanth, update `docs/UI.md`, `docs/Workflow.md`, `docs/UI_API.md`, rehearse and freeze.

**Acceptance:** the vertical-slice test passes; Worker cannot open Reviewer or Admin pages; Reviewer cannot open the Trace Viewer; Admin cannot approve.

---

## 4. Review

| Author | Reviewer |
|---|---|
| Ilham | Kavibarath |

You also review Kavibarath's portal PRs and, as final merger, Tharshanth's docs.

Reviewers check: no frozen file touched, storage guard present, tests, real data only, honest labels.

---

## 5. Timeline (from the architecture review)

| When | Work |
|---|---|
| 29 Nov | Nothing on `main`. MVP submission goes out as it is. |
| 30 Nov | Agree interfaces (section 2). Ilham: storage guard, `db.py`, auth, rbac. Everyone creates their branch from `portal/main`. |
| 30 Nov - 1 Dec (Phase 1) | Login, roles, role navigation, existing pages behind checks, reviewer identity from account. Submissions service (Kavibarath) and knowledge service (Tharshanth) built against the stub Principal. |
| 2 - 3 Dec (Phase 2) | The vertical slice works end to end. My Submissions, claiming, self-approval block, full-field correction, Review History, Knowledge Search, Approved Knowledge, chat log, feedback, issue reports. |
| 4 - 5 Dec (Phase 3) | Issues & Escalations, Admin pages, trace statistics, consistency check, audio submission if time allows. |
| 6 Dec | Docs, retake screenshots, rehearse the demo, freeze the code. |
| 7 Dec | Grand Finale. |

If a phase slips: **cut breadth, not the slice.** Cut order: audio submission, Admin Audit Log, Agent & Safety Monitor detail, Worker Dashboard extras.

---

## 6. Planned, not built (Roadmap page and docs only)

Saved unpublished correction drafts with multiple versions; archiving or marking knowledge outdated (changes retrieval, needs a test that results are identical when nothing is archived); image and document attachments; single sign-on (`st.login`); per-machine reviewer scope and two-person approval; editable settings; recording the store revision in `run_meta.json`; isolating test fixtures from the real `logs/`.

Per-user permission editing is **rejected**: three fixed roles. Admin has no approval rights.
