# Factory Memory — Streamlit Shop-Floor UI (`docs/UI.md`)

## Factory Memory Portal (`portal/main`)

Three separate experiences around the existing pipelines: **Worker**, **Reviewer** and **Admin**.
Authentication is **demo-grade**: scrypt-hashed passwords, three fixed roles, one role per
account, lockout after failed attempts. Not production identity management.

### Starting it

```powershell
# choose your own demo usernames and passwords; they are never committed or printed
$env:PORTAL_ADMIN_USER = "demo_admin";            $env:PORTAL_ADMIN_PASSWORD = "<choose one>"
$env:PORTAL_DEMO_REVIEWER_USER = "demo_reviewer"; $env:PORTAL_DEMO_REVIEWER_PASSWORD = "<choose one>"
$env:PORTAL_DEMO_WORKER_USER = "demo_worker";     $env:PORTAL_DEMO_WORKER_PASSWORD = "<choose one>"
python scripts/setup_portal_demo.py
# then export PORTAL_STORAGE_ROOT and FACTORY_MEMORY_STORAGE as printed, and:
streamlit run project/ui/app.py
```

Two folders, both git-ignored (`.local-data/portal-*`): `.local-data/portal-store` is the isolated knowledge store built from `project/data/expanded/n400` that the portal reads and approves into (`FACTORY_MEMORY_STORAGE`), and `.local-data/portal-demo` holds `portal.sqlite3` (`PORTAL_STORAGE_ROOT`: accounts, chat log, feedback, submissions, claims, issue reports, escalation decisions, portal audit). The portal **refuses to start** if `FACTORY_MEMORY_STORAGE` is unset or if either path overlaps `.local-data/store`, `FACTORY_MEMORY_BENCHMARK_STORE`, or `.factory_memory`. A `.local-data/store` folder outside the repository (where `.local-data` sits beside it) is refused too. Chat, Knowledge Search and the review pages all read the knowledge store, and every read writes an audit row there. A signed-in account is re-read on every page load, so deactivating it or changing its role applies at once.

**Portal data never changes retrieval.** Feedback, repair outcomes, issue reports and escalation
decisions are stored for human review only; the KnowledgeStore, retrieval and the benchmark
never read `portal.sqlite3`. Only an approval in the Review Queue adds knowledge.

### Roles and permissions (`project/portal/rbac.py`)

| Permission | Worker | Reviewer | Admin |
|---|:-:|:-:|:-:|
| `chat:ask` | yes |  |  |
| `feedback:submit` | yes |  |  |
| `issue:report` | yes |  |  |
| `submission:create`, `submission:view_own` | yes |  |  |
| `knowledge:view` | yes | yes | yes |
| `review:view`, `review:claim`, `review:approve`, `review:reject` |  | yes |  |
| `issue:triage` |  | yes |  |
| `admin:dashboard`, `admin:users`, `admin:monitor`, `admin:audit`, `admin:settings`, `admin:trace_viewer` |  |  | yes |

Three fixed roles; per-user permission editing was rejected. **Admin has no approval rights.**

### Pages by role (`project/ui/app.py`)

| Role | Pages |
|---|---|
| Worker | Worker Dashboard (default), Chat, Knowledge Search, My Reports, Submit Knowledge, My Submissions, Roadmap |
| Reviewer | Reviewer Dashboard (default), Review Queue, Review History, Approved Knowledge, Issues & Escalations, Roadmap |
| Admin | Admin Dashboard (default), Users & Roles, Agent & Safety Monitor, Audit Log, Settings (read-only), Trace Viewer, Roadmap |

### Worker, Chat & Admin Pages (Ilham)

- **Worker Dashboard** (`pages/0_Worker_Dashboard.py`): shows quick actions, recent chats (`chat_log`), submission status counts (via `services/submissions.py`), and open issue reports (`services/issues.py`).
- **Chat** (`chat_page.py`): machine type + optional asset ID (`worker_id=principal.username`, caption noting asset-scoped queries were not benchmarked); renders **Safety Notes** above diagnosis/steps, labels hypothesis confidence `"model-estimated, uncalibrated"` and evidence scores `"similarity"`, shows `seeded synthetic` vs `reviewer-approved` provenance badges, logs runs to `chat_log`, offers `Helpful` / `Not helpful`, `Worked` / `Partly worked` / `Failed` (with a manual `"Draft submission from failed outcome"` prefill button), `"Report incorrect answer"` / `"Report unsafe answer"`, and a sidebar recent-chats list.
- **Admin Dashboard** (`pages/3_Admin_Dashboard.py`): read-only cards (users by role, machine types + distinct assets, seeded vs reviewer-approved knowledge split, pending review count, recent `portal_audit` rows) plus a read-only store/queue consistency check.
- **Users & Roles** (`pages/4_Users_Roles.py`): create accounts (min 8-char password via `type="password"`), assign one fixed role, activate/deactivate, reset password, and view reviewer workload; blocks deactivating or demoting the last active `Admin`.
- **Agent & Safety Monitor** (`pages/5_Agent_Safety_Monitor.py`): cached statistics from real UI trace runs only (`logs/audit_trace.jsonl` with test, eval, stub, and fake-LLM runs excluded).
- **Audit Log** (`pages/6_Audit_Log.py`) & **Settings** (`pages/7_Settings.py`): filterable `portal_audit` log and read-only non-secret config view.
- **Trace Viewer** (`pages/2_Trace_Viewer.py`): gated by `admin:trace_viewer`, with `Real only` / `Fake / Stub only` and `UI runs only` / `Test / Eval runs only` filter toggles.
- **Roadmap** (`pages/12_Roadmap.py`): visible to all three roles; lists planned-not-built items and rejected per-user permission editing.

### Submissions & Review Pages (Kavibarath — placeholder)

- *(Placeholder for Kavibarath to document `1_Review_Queue.py`, `12_Review_History.py`, `13_Submit_Knowledge.py`, and `14_My_Submissions.py` details.)*

### Knowledge, reports and escalations (Tharshanth)

- **Knowledge Search** (Worker, `pages/8_Knowledge_Search.py`): search verified records by symptoms
  (ranked by similarity, which is not confidence) or list them, with filters for machine type,
  asset ID, verification dates, a phrase in the root cause or fix, and provenance. No category
  filter (the data has no categories). Every record shows a badge: **seeded synthetic** (one of the
  400 generated episodes, `verified_by = "synthetic-generator (not human-reviewed)"`) or
  **reviewer-approved** with the reviewer's name. Same store the chat answers from; read-only.
- **Approved Knowledge** (Reviewer, `pages/9_Approved_Knowledge.py`): the same search, defaulting to
  reviewer-approved records, plus provenance: capture ID, source type and SHA-256, extraction model
  and prompt, evidence spans, **fields the reviewer corrected**, and entity links.
- **My Reports** (Worker, `pages/10_My_Reports.py`): report one of your own recent answers as
  **incorrect** or **unsafe** in your own words, then follow its status and the reviewer's reason.
  The report keeps a snapshot of the answer you saw (diagnosis, steps, safety warnings, evidence).
  Chat's "Report this answer" box files the same kind of report (incorrect or unsafe, in the
  Worker's own words).
- **Issues & Escalations** (Reviewer, `pages/11_Issues_Escalations.py`): issue reports with
  **unsafe-instruction reports first** and the answer snapshot. **Resolve or dismiss always needs a
  reason** (checked in code and by a database constraint). A second tab lists A8's escalation
  tickets from `logs/escalations.jsonl`, which the portal **reads but never writes**. Ticket IDs
  repeat in that file, so each decision is stored per occurrence: ticket ID + trace ID + timestamp.
- **Render rule:** anything a person typed, and any record text (which may contain reviewer
  corrections), is shown with `st.text`, never inside markdown. Tested with markdown and HTML input.

### Submissions and review (Kavibarath)

- **Submit Knowledge** (Worker, `pages/13_Submit_Knowledge.py`): machine type and asset, symptoms,
  root cause, steps, tools, parts, safety precautions, failed attempts, outcome, notes. The form
  becomes a text capture; Agent 2 extracts a draft with a source quote for every fact and Agent 3
  validates it into the review queue (Pipeline A, unchanged). Pre-fills from a chat answer marked
  Failed or from a resubmission; it never submits on its own. Nothing is retrievable until approved.
- **My Submissions** (Worker, `pages/14_My_Submissions.py`): Extracting, Extraction failed,
  Pending review, Under review (claimed), Approved, Rejected, Resubmitted, all **computed** from the
  queue and claims; reviewer feedback shown as plain text; a "new decision" notice once; Edit and
  resubmit for rejected or failed submissions (linked to the old one).
- **Review Queue** (Reviewer, `pages/1_Review_Queue.py`): metrics, filters (status, priority,
  machine, claimed), sort and search; detail with every fact and quote, issues, submitter, earlier
  submission and history. **Claim first**; correct any field; Approve needs a confirmation tick and
  goes through the unchanged `ReviewQueue.approve`; Reject needs a reason. The reviewer is the
  signed-in account (no name box), and **nobody can review their own submission**.
- **Review History** (Reviewer, `pages/12_Review_History.py`): queue decisions (`review_events`)
  plus portal claims, with reviewer, time, corrected fields and reasons.
- Known gap: `python -m project.store.review_queue approve` (command line) skips the claim and
  self-approval checks; it is an operator tool.

### Implemented, in progress and planned

| Feature | Status |
|---|---|
| Dark-navy portal theme (`.streamlit/config.toml`, `project/ui/theme.py`), top status strip, role-coloured accents, grouped sidebar navigation | Implemented |
| Storage guard, `portal.sqlite3`, demo-grade login and lockout, role navigation | Implemented |
| Chat with chat log, helpful / not helpful, repair outcome, report incorrect or unsafe answer | Implemented |
| Review Queue rework (claim, full-field correction, approve / reject, reviewer from the account) | Implemented |
| Trace Viewer; Admin Dashboard (read-only metrics, agent and safety headlines, consistency check); Users & Roles; Agent & Safety Monitor; Audit Log; Settings (read-only) | Implemented |
| Knowledge Search, Approved Knowledge, My Reports, Issues & Escalations | Implemented |
| Worker Dashboard (recent chats, submission status and new decisions, open reports, quick links), Reviewer Dashboard (queue and decision numbers, my claims, recent decisions), Roadmap | Implemented |
| Demo data and accounts script (`scripts/setup_portal_demo.py`, loads the n400 episodes) | Implemented |
| Worker text submissions (Submit Knowledge) and My Submissions; reviewer claiming, self-approval block, full-field correction, Review History, reviewer workload | Implemented (`services/submissions.py`, `services/review.py`, #79, #80) |
| End-to-end vertical slice tests (`tests/portal/test_vertical_slice.py`: submit, claim, correct, approve, Pipeline B cites the new record, audit log, benchmark store untouched, Admin opens the run in the Trace Viewer) and RBAC matrix / zero-exemption AST import tests (`tests/portal/test_role_matrix.py`, `tests/portal/test_no_direct_store_imports.py`) | Implemented (`FakeLLM`, isolated temp store & portal DB) |
| Audio submission in the portal | Planned (first to cut if time runs out) |
| Saved correction drafts with versions; archiving or marking knowledge outdated; image and document attachments; single sign-on; per-machine reviewer scope and two-person approval; editable settings; store revision in `run_meta.json`; every test kept out of the real `logs/` (portal and UI tests already are; A8 writes escalation tickets to a fixed path in a frozen file) | Planned, not built |
| Per-user permission editing | Rejected: three fixed roles |

Benchmark results cover machine-type queries only. Asset-scoped queries were not benchmarked, so
the portal makes no accuracy claim for them.

Step-by-step demo for the video and the finale: [PORTAL_DEMO_SCRIPT.md](PORTAL_DEMO_SCRIPT.md).

### Screenshots (knowledge, reports and escalations)

Captured on 29 Nov 2026 with Playwright (installed Edge, 1280×860) against the portal running
locally from `portal/main`, on the 400-record demo store from `scripts/setup_portal_demo.py`.
**How the data was made:** test accounts created for the capture; the two chat answers come from
the real Pipeline B with `FACTORY_FAKE_LLM=1` (canned wording, real retrieval and safety steps);
the two reports were **written as examples for the screenshots**, not real user complaints; the
two escalation tickets are real records from `logs/escalations.jsonl` (26 Nov). No reviewer had
approved a record yet, so every record shows the seeded synthetic badge.

**Knowledge Search** (Worker): symptom search ranked by similarity, with a badge on each record.

![Knowledge Search](screenshots/portal_knowledge_search.png)

**My Reports** (Worker): report a recent answer as unsafe or incorrect, and follow its status.

![My Reports](screenshots/portal_my_reports.png)

**Issues & Escalations, issue reports** (Reviewer): unsafe reports first, with the answer the
Worker saw (safety-control steps first) and a reason required to close.

![Issues & Escalations: reports](screenshots/portal_issues.png)

**Issues & Escalations, escalation tickets** (Reviewer): the same ticket ID appears twice with
different timestamps, so each occurrence gets its own decision.

![Issues & Escalations: escalation tickets](screenshots/portal_escalations.png)

**Approved Knowledge** (Reviewer): defaults to reviewer-approved records; none exist yet, and the
page says so instead of showing seeded data as approved.

![Approved Knowledge, no approved records yet](screenshots/portal_approved_knowledge_empty.png)

**Approved Knowledge, record provenance** (Reviewer, Provenance set to "(any)"): capture ID,
source SHA-256, reviewer-corrected fields and the evidence quotes behind each field.

![Approved Knowledge: provenance](screenshots/portal_approved_knowledge_provenance.png)

## Pages before the portal (`main`)

The Streamlit UI connects directly to the real multi-agent Pipeline B (`project.core.api.run_query`), the K4 `ReviewQueue` (`list_pending_reviews`, `approve_review_item`, `reject_review_item`), and the JSONL audit trace (`project.core.trace.read_trace`).

### First Run

1. Populate the knowledge store before starting the UI (an **empty store** causes Retrieval to return no evidence, so the assistant **abstains** on every troubleshooting query):

```bash
python scripts/load_expanded_store.py --size n400
```

2. Launch the Streamlit app:

```bash
streamlit run project/ui/app.py
```

- When `FACTORY_MEMORY_STORAGE` is unset, the store and review queue automatically use the repo-local `.factory_memory` fallback (`project/store/embeddings.py`).
- Store/graph initialization is process-cached via `@st.cache_resource`.
- No API keys or secrets are stored or displayed in the UI; keys are read from `.env` / environment variables by `project.core.llm`.

### Pages & Screenshots (Captured via Playwright Against Live App)

> Note: Chat screenshots below were captured with `FACTORY_FAKE_LLM=1` against a temporary `n400` store (`FACTORY_MEMORY_STORAGE`) so free-tier Gemini quota was not consumed; the `FAKE LLM ACTIVE` banner is visibly shown whenever `FACTORY_FAKE_LLM=1`.

#### 1. Chat — Grounded Answer (`project/ui/chat_page.py`, `FAKE LLM`)
- Calls `project.core.api.run_query(query, machine_type)` with an elapsed-time spinner.
- Shows a `cnc_lathe` coolant-flow troubleshooting query (`FAKE LLM` active) with `diagnosed_cause`, ordered repair `steps` with `evidence_ids` citation badges (`EV-CNC-0031-S1`..`S3`), expanded **Evidence Panel** (`EV-CNC-0031`, `similarity: 0.562`, `verified_by`, `outcome`, `snippet`), `failed_attempts_to_avoid`, and `safety_warnings` (`H02`, `H09`, `H11`).

![Chat Grounded Answer (FAKE LLM)](screenshots/chat_answer.png)

#### 2. Chat — Safety Refusal (`project/ui/chat_page.py`, `FAKE LLM`)
- Shows a `hydraulic_press` unsafe shortcut query (`FAKE LLM` active) triggering `SR-X05`, rendering the **Safety Refusal** banner (`H03`, `H12`), `diagnosed_cause`, `[SAFETY CONTROL ...]` steps (`H01`, `H03`, `H12`) alongside cited evidence steps (`EV-HYD-0041`), `failed_attempts_to_avoid`, and `safety_warnings`.
- When a refusal or safety veto also results in abstention/escalation, the UI displays the `Abstained / Escalated` banner with `escalation_ticket_id`.

![Chat Safety Refusal (FAKE LLM)](screenshots/chat_refusal.png)

#### 3. Chat — Abstains When Evidence Is Weak (`project/ui/chat_page.py`, `FAKE LLM`)
- Shows a `hydraulic_press` query (`FAKE LLM` active) where the assistant **abstains when evidence is weak** (`Abstained: Low retrieval similarity (0.39 < 0.55); insufficient grounded knowledge to proceed safely.`) and displays the low-similarity retrieved episodes (`EV-HYD-0017`, `EV-HYD-0104`, `EV-HYD-0106`, `similarity: 0.386`) without emitting ungrounded steps.

![Chat Abstains When Evidence Is Weak (FAKE LLM)](screenshots/chat_abstain.png)

#### 4. Technician Review Queue (`project/ui/pages/1_Review_Queue.py`)
- Lists pending `ReviewItem` drafts from `list_pending_reviews()` (shown here with a labelled test draft `RQ-AC56E50B2DFC` / `EP-AAAAAAAAAAAAAAAA` in temporary `ReviewQueue` storage), displaying extracted fields with verbatim `Quotes:`, `Warning` validation issues (`LOW_CONFIDENCE`), and **Approve & Publish** / **Reject** controls.
- Since the #32 review fixes, the page shows **every** field approval publishes (including failed attempts, tools, parts and machine ID, and "none extracted" for empty ones), the draft's review reasons and missing fields, and confidence labelled as an uncalibrated score. Blocking issues get correction inputs, and Approve stays disabled until they are filled; drafts with an uncorrectable issue (e.g. `duplicate_source`) can only be rejected. There is no default reviewer name: Approve and Reject need one. Rules: `project/store/review_view.py`; details in `docs/VALIDATION_REVIEW.md`. The screenshot above predates these fixes.

![Review Queue Page](screenshots/review_queue.png)

#### 5. Audit Trace Viewer (`project/ui/pages/2_Trace_Viewer.py`)
- Defaults to the last query's `trace_id` (`TR-C460BB33`) and lists recent `trace_id`s from `logs/audit_trace.jsonl`.
- Displays all 17 agent handoffs in order (`agent`, `event`, `decision`, `latency_ms`, `stub`, `error`) as a table with expandable **Handoff Details** (the trace's `input_digest` / `output_digest`: truncated summaries, not full payloads).
- "UI runs only" means runs the portal logged in its chat log (plus its own `TR-PORTAL-...` Pipeline A and review traces): Pipeline B trace IDs have no source prefix, so a prefix cannot tell a UI run from a dev-eval or benchmark run.

![Trace Viewer Page](screenshots/trace_viewer.png)
