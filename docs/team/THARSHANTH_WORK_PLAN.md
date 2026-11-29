# Tharshanth A: Work Plan, Progress Tracker and PR Log

**Team Akatsukii · SLIIT · Innodata AI Catalyst '26 (University Track)**  
**Role:** Data, human study and documentation · **Share:** 20% (20 of 100 planning points) · **PR reviewer:** Kajanan K  
**Repo:** https://github.com/ilhamn3/Akatsukii-Sliit  
**Deadlines:** MVP / project plan **29 Nov 2026, 11:59 PM** · Grand Finale **7 Dec 2026**

**What you own:** Fault catalogue, synthetic data generator, frozen test set, human-baseline study, PROJECT_DETAILS.md, README and data documentation.

> **Rule for every PR:** update the **Done %** column in section 1 of this file, add a row to the **PR log** (section 7), run `python scripts/progress.py --write`, and commit the result **in the same PR**. Reviewer checks that the claimed % matches the evidence.

## 1. Progress tracker

<!-- PROGRESS:START -->
**Overall: 18.5 / 20 points · 92% complete**

| WP | Title | Weight | Earned | WP % |
|---|---|---:|---:|---:|
| WP2 | Synthetic data and test set | 12 | 12 | 100% |
| WP8 | Human baseline study | 5 | 4.2 | 85% |
| WP9 | Documentation (Tharshanth's part) | 3 | 2.2 | 75% |
<!-- PROGRESS:END -->

**How to update:** edit only the **Done %** column below (0-100). Points earned = Pts x Done %. A subtask is 100% only when it meets its "done when" in section 3 and has been reviewed. Partial progress is fine (25 / 50 / 75%).

#### WP2 – Synthetic data and test set (12 pts)

| ID | Subtask | Pts | Due | Done % |
|---|---|---|---|---|
| 2.1 | Fault catalogue (~40 failure modes) with hazards across 5 machine types | 3 | 23 Nov | 100% |
| 2.2 | Seeded generator script (reproducible) | 2 | 23 Nov | 100% |
| 2.3 | ~400 repair episodes, 12 technicians, spoken-style narratives, ground-truth labels | 2 | 24 Nov | 100% |
| 2.4 | Audio subset for the speech-to-text path | 1 | 26 Nov | 100% |
| 2.5 | 60 held-out queries in 4 tiers, gold answers, dev split, frozen with hash | 2 | 24 Nov | 100% |
| 2.6 | Expanded stores for scalability tests (100 / 400 / 2,000 records) | 1 | 26 Nov | 100% |
| 2.7 | Synthetic-data disclosure text | 1 | 29 Nov | 100% |

#### WP8 – Human baseline study (5 pts)

| ID | Subtask | Pts | Due | Done % |
|---|---|---|---|---|
| 8.1 | Consent form and study protocol | 1 | 26 Nov | 100% |
| 8.2 | Recruit at least 5 volunteers | 1 | 27 Nov | 100% |
| 8.3 | Timed answers and manual extraction runs | 2 | 28 Nov | 75% |
| 8.4 | Anonymised, shuffled answers prepared for blind grading | 1 | 28 Nov | 75% |

#### WP9 – Documentation (Tharshanth's part) (3 pts)

| ID | Subtask | Pts | Due | Done % |
|---|---|---|---|---|
| 9.1 | README.md (overview, setup, execution guide) | 1 | 29 Nov | 75% |
| 9.2 | docs/Workflow.md | 1 | 29 Nov | 75% |
| 9.3 | docs/PROJECT_DETAILS.md with every AI model/tool declared | 1 | 29 Nov | 75% |

## 2. Files and folders you own

Proposed repo layout (adjust if the existing repo differs, but keep the competition-required files: `project/main.py`, `project/requirements.txt`, `README.md`, `docs/Proposal.docx`, `docs/Workflow.md`, `docs/PROJECT_DETAILS.md`, `project-demo.mp4`).

| Path | What it is |
|---|---|
| `project/data/fault_catalogue/` | About 40 failure modes with symptoms, root causes, fixes, wrong fixes, hazards |
| `project/data/generator.py, project/data/episodes/` | Seeded generator and about 400 repair episodes (12 simulated technicians) |
| `project/data/test_set/ (queries, gold answers, dev split, hash file)` | 60 held-out queries in 4 tiers; frozen with a committed hash |
| `project/data/audio/, project/data/expanded/` | Audio subset and expanded stores (100 / 400 / 2,000 records) |
| `project/human_study/ (protocol, anonymised results)` | Human baseline. **Never commit signed consent forms or personal details.** |
| `README.md, docs/Workflow.md, docs/PROJECT_DETAILS.md` | Required documentation, AI-tool declaration, data disclosure |

## 3. Planned PRs and PR descriptions

One PR per row, small and focused. Branch from `main`, title format `[WP<N>] what`, reviewer **Kajanan K**. Use the PR template (`.github/pull_request_template.md`) and start from the description below.

| PR | Branch | Subtasks | Pts | Merge by |
|---|---|---|---|---|
| T1 | `wp2/fault-catalogue` | 2.1 | 3 | 23 Nov |
| T2 | `wp2/generator-episodes` | 2.2, 2.3 | 4 | 24 Nov |
| T3 | `wp2/test-set-freeze` | 2.5 | 2 | 24 Nov |
| T4 | `wp2/audio-expanded-stores` | 2.4, 2.6 | 2 | 26 Nov |
| T5 | `wp8/study-protocol` | 8.1 | 1 | 26 Nov |
| T6 | `wp8/study-results` | 8.2, 8.3, 8.4 | 4 | 28 Nov |
| T7 | `docs/readme-workflow` | 9.1, 9.2 | 2 | 29 Nov |
| T8 | `docs/project-details-disclosure` | 9.3, 2.7 | 2 | 29 Nov |

### T1: [WP2] Fault catalogue with hazards

- **Branch:** `wp2/fault-catalogue` · **Merge by:** 23 Nov · **Subtasks:** 2.1 · **Reviewer:** Kajanan K
- **Summary:** Adds the fault catalogue: about 40 failure modes across 5 machine types, each with symptoms, error codes, true root cause, valid fixes, common wrong fixes and hazards.
- **Done when:** Catalogue validates against Ilham's schema; every failure mode has at least one hazard entry or an explicit "none"; hazard list shared with Ilham for the Safety rule base.

### T2: [WP2] Seeded generator, ~400 episodes and narratives

- **Branch:** `wp2/generator-episodes` · **Merge by:** 24 Nov · **Subtasks:** 2.2, 2.3 · **Reviewer:** Kajanan K
- **Summary:** Adds the seeded generator and produces about 400 repair episodes from 12 simulated technicians, with LLM-written spoken-style narratives and separate ground-truth labels.
- **Done when:** Running the generator with the same seed reproduces the same data; narratives include fillers, jargon and omissions; ground truth is stored separately; a sample set is handed to Kavibarath and Kajanan.

### T3: [WP2] Frozen 60-query test set and dev split

- **Branch:** `wp2/test-set-freeze` · **Merge by:** 24 Nov · **Subtasks:** 2.5 · **Reviewer:** Kajanan K
- **Summary:** Adds the 60 held-out queries (easy / medium / hard / adversarial), gold answers, a separate dev split and the SHA-256 hash of the frozen test set.
- **Done when:** Tier counts documented; hash file committed; a short note states that the test set is never used for prompt tuning (dev split only). **Deadline is strict: blocks extraction evaluation and the benchmark.**

### T4: [WP2] Audio subset and expanded stores

- **Branch:** `wp2/audio-expanded-stores` · **Merge by:** 26 Nov · **Subtasks:** 2.4, 2.6 · **Reviewer:** Kajanan K
- **Summary:** Adds an audio subset for the speech-to-text path and expanded stores at 100, 400 and 2,000 records.
- **Done when:** Audio clips transcribe in Agent 1; expanded stores load into the knowledge store; sizes documented.

### T5: [WP8] Consent form and human-study protocol

- **Branch:** `wp8/study-protocol` · **Merge by:** 26 Nov · **Subtasks:** 8.1 · **Reviewer:** Kajanan K
- **Summary:** Adds the consent form template and the written protocol (tasks, timing, materials, how answers are anonymised).
- **Done when:** Protocol is clear enough for a volunteer to follow without help; no personal data in the repo.

### T6: [WP8] Human baseline: volunteers, timed runs, blind-grading sheets

- **Branch:** `wp8/study-results` · **Merge by:** 28 Nov · **Subtasks:** 8.2, 8.3, 8.4 · **Reviewer:** Kajanan K
- **Summary:** Adds anonymised results from at least 5 volunteers (timed answers and manual extraction) and the shuffled, anonymised sheets for blind grading.
- **Done when:** At least 5 participants; consent obtained for all; results contain no names; time per task recorded; format is readable by Kajanan's harness.

### T7: [Docs] README.md and Workflow.md

- **Branch:** `docs/readme-workflow` · **Merge by:** 29 Nov · **Subtasks:** 9.1, 9.2 · **Reviewer:** Kajanan K
- **Summary:** Writes the project README (overview, setup, how to run) and docs/Workflow.md.
- **Done when:** A teammate can follow the README on a clean machine and run `main.py`; the workflow matches the final architecture.

### T8: [Docs] PROJECT_DETAILS.md and synthetic-data disclosure

- **Branch:** `docs/project-details-disclosure` · **Merge by:** 29 Nov · **Subtasks:** 9.3, 2.7 · **Reviewer:** Kajanan K
- **Summary:** Writes docs/PROJECT_DETAILS.md with every AI model, service and AI coding assistant declared (each member sends their list), third-party components and the synthetic-data disclosure.
- **Done when:** All four members' tool lists are included; the synthetic nature of the data is stated clearly; no secrets.

## 4. Handoffs

**You deliver**

| By | To | What |
|---|---|---|
| by 23 Nov | Ilham | Hazard list for the Safety rule base |
| 24 Nov | Kavibarath, Kajanan | Frozen test set, sample episodes, audio (blocks extraction evaluation and the benchmark) |
| 28 Nov | Kajanan | Anonymised human-baseline results |

**You depend on**

| By | From | What |
|---|---|---|
| 22 Nov | Ilham | Schemas for the record format |
| by 24 Nov | Kavibarath, Kajanan | Confirm the test-set format works for their modules |
| 28 Nov | Kajanan | Final benchmark results to reference in docs |

## 5. Your timeline

| Date | Plan |
|---|---|
| 21-22 Nov | Fault catalogue with hazards; ontology draft; generator script |
| 23-24 Nov | Generate episodes, narratives and 60 queries; **freeze test set by 24 Nov** |
| 25-26 Nov | Audio; expanded stores (100 / 400 / 2,000); consent form and study protocol |
| 27 Nov | Recruit volunteers; run human baseline |
| 28 Nov | Finish human baseline; blind grading sheets |
| 29 Nov | PROJECT_DETAILS.md, README, Workflow.md, data disclosure |
| 30 Nov - 6 Dec | Finale slides (max 10) with Kajanan |
| 7 Dec | Timekeeping, slides, Q&A |

## 6. Rules and competition items you own

- **The test set is never used for prompt tuning.** Tuning uses the separate dev split.
- Synthetic data must be clearly disclosed everywhere it is used.
- Human study: get consent from every volunteer; commit only anonymised results.
- Collect every member's list of AI tools and coding assistants for PROJECT_DETAILS.md.
- Third-party components and reused code must be acknowledged in the documentation.
- Original work built during the competition; reused components and pre-existing code must be disclosed.
- Declare every AI model, service and coding assistant you use (send your list to Tharshanth for `docs/PROJECT_DETAILS.md`).
- Everyone must be able to explain the full architecture and benchmark method at the finale Q&A, not only their own modules.

## 7. PR log (add one row per PR, newest at the bottom)

| PR # | Date | Title | Subtasks | Work done in this PR | My progress before -> after | Reviewer |
|---|---|---|---|---|---|---|
| #6 | 23 Nov | [WP2] Fault catalogue with hazards | 2.1 (0->75%) | 40 failure modes across 5 machine types, hazards.json, build and validate scripts | 0% -> 11% | Kajanan K |
| #16 | 25 Nov | [WP2] Seeded generator, 400 episodes and narratives | 2.2 (0->75%), 2.3 (0->75%) | Seeded stdlib generator, 400 episodes from 12 simulated technicians (audio debriefs and shift logs), separate ground truth validated against RepairRecord, samples.json for hand-off, 8 tests | 11% -> 26% | Ilham MM |
| #17 | 25 Nov | [WP2] Frozen 60-query test set and dev split | 2.5 (0->75%) | 60 test queries (20 easy / 20 medium / 10 hard / 10 adversarial) with gold answers, separate 20-query dev split, FROZEN.sha256 with --verify and an overwrite guard, no-tuning rule in README, 9 tests | 26% -> 34% | Ilham MM |
| #18 | 25 Nov | [WP8] Consent form and human-study protocol | 8.1 (0->75%), 2.1 (75->100%) | Consent form template, full protocol (packets, session script, timing, CSV formats, anonymisation and blind-grading steps), private/ folder git-ignored. 2.1 to 100%: #6 merged and the Safety agent loads hazards.json | 34% -> 41% | Ilham MM |
| #19 | 26 Nov | [WP2] Audio subset and expanded stores | 2.4 (0->50%), 2.6 (0->100%) | 12 synthetic audio clips (7.3 min, 5 machines, 6 clean / 6 with plant noise, reference transcripts); nested stores n100 / n400 / n2000 as VerifiedEpisode envelopes, all 2,500 validated against the store model; 7 tests. All three stores load through scripts/load_expanded_store.py into KnowledgeStore (100 / 400 / 2,000 rows, reload is idempotent). Pending: Agent 1 transcription check (Kavibarath) | 41% -> 49% | Ilham MM |
| #28 | 27 Nov | [Docs] README and Workflow.md match the code on main | 9.1 (0->75%), 9.2 (0->75%) | README rewritten from the code: honest status table, real setup (Python 3.10-3.13, .venv, env variables the code reads), run guide, data checks, troubleshooting, docs index, team. Every command run: smoke test, store load, query, UI, data checks, safety cases, 237 tests pass; 4 errors found and fixed (missing machine type, dev-eval overwriting committed results, demo --fake-llm crash, slow-network model download). Workflow.md rewritten to the real graph (safety after plan, FAISS not ChromaDB, every draft human-reviewed, abstention and LOTO checks, real trace format, HITL status). Pending: real Gemini run, teammate clean-machine check | 49% -> 56% | Ilham MM |
| #39 | 28 Nov | [WP8] Human baseline results and blind-grading sheet | 8.2 (0->75%), 8.3 (0->75%), 8.4 (0->75%) | Remote, self-timed study (protocol 11-11b): 5 valid participants (P01, P03, P04, P05, P06), 60 timed answers and 10 extraction rows, 48 of 60 test queries (packets A, C, D, E; packet A twice). Packet B excluded: two submissions had no or unverifiable times; a labelled AI arm is kept in simulated/, never mixed with human data. Blind grading sheet built (60 answers, key in private/); rebuild with --system once system answers exist. Pending: consent screenshots, participant background, Kajanan review | 56% -> 71% | Kajanan K |
| #41 | 28 Nov | [WP8] Participant background | 8.2 (75%, no change) | Self-reported study area and hands-on experience added by code for P01, P03, P04, P05, P06 (3 engineering, 2 IT; 4 some, 1 none); summary added to protocol 11b; build_grading --check passes. No names or other personal data | 71% -> 71% | Kajanan K |
| #53 | 28 Nov | [WP8] Consent record and AI-use check | 8.2 (75%, no change) | Protocol 11b: written consent from all 5 participants, given on 28 Nov after the sessions and before the withdrawal deadline (recorded as a deviation from 11a; screenshots in the git-ignored private/ folder only); P04 and P05 confirmed they used only the repair log, no AI or internet. Missed #41, which was merged before these two commits were pushed | 71% -> 71% | Kajanan K |
| #55 | 29 Nov | [Docs] PROJECT_DETAILS.md and synthetic-data disclosure | 2.7 (0->75%) | docs/SYNTHETIC_DATA.md (what is synthetic, how it was generated, what is not, who checked it, limitations, rebuild commands; first added in #28). PROJECT_DETAILS section 2.2 corrected to the generated figures and 2.4 added; section 4.3 rows for Tharshanth's T1-T8 work (T1 from the original claude.ai chat, Opus 5.5), the human-study results, the blind set (already run; set 2 being prepared) and the packet B AI arm (tool not recorded); Ilham's and Kajanan's Antigravity use and Ilham's Claude use named; duplicate packet B row removed; section 4.1 primary LLM corrected to gemini-3.5-flash-lite. Kavibarath's rows (Codex, Claude Code, Groq) confirmed by him, named, and one missing row added (background-noise flag, #47/#48 follow-ups) | 71% -> 75% | Ilham MM |
| #60 | 29 Nov | [Docs] Credit 9.3 for #55 | 9.3 (0->75%) | #55 (T8) covered subtasks 9.3 and 2.7, but its log row only raised 2.7. 9.3 done-when is met by #55: all four members' AI tools declared in PROJECT_DETAILS 4.3 (each confirmed by the member, each row naming who used the tool), runtime models in 4.1 corrected, no secrets; approved and merged by Ilham. Tracker fix only, no other changes | 75% -> 79% | Kajanan K |
| #62 | 29 Nov | [WP8] Blind grading sheet with frozen run 1 system answers; 2.4 audio check | 8.4 (75%, no change), 2.4 (50->75%) | 2.4 (meant for #60, which merged before that commit): the pending Agent 1 check is done in docs/AUDIO_CAPTURE_EVAL.md (Kavibarath, 28 Nov), Agent 1 / local Whisper base on all 12 clips with WER per clip; stores and sizes already done in #19. Sheet rebuilt with the final benchmark run 1 outputs (results/bench/final, tag v0.95-test-run1): 60 human, 60 multi-agent and 60 baseline answers, shuffled under random IDs, grouped by query; key in private/ only. build_grading.py now reads the harness raw files as they are: latency_ms, the last row per query/run (same rule as the benchmark report; 8 retried multi-agent queries), and cause_2/cause_3 from alternative_hypotheses so systems get the same three cause slots as humans; 1 new test, 48 data tests pass. Labelled "frozen run 1 (pre-fix)" in grading/README.md. Review fix (Ilham): citation IDs and refusal flags moved off the sheet into the private key and graded_answers.csv (system refusal, abstained and escalated kept separate); README lists the remaining style hints (22 "(no steps)" system rows); new leak test; unblind round-trip checked on a made-up graded copy; 49 data tests pass | 79% -> 80% | Kajanan K |
| #63 | 29 Nov | [Docs] Review pass: Done % after review | 2.2, 2.3, 2.4, 2.5, 2.7, 8.1, 8.2 | 2.2, 2.3: #16 and #17 (seed 42 rebuild test, ground truth validated). 2.4: 12 clips and manifest hashes (project/data/audio/), Agent 1 WER run in #44. 2.5: FROZEN.sha256 passes (build_test_set.py --verify). 2.7: #55, docs/SYNTHETIC_DATA.md. 8.2: five participants, written consent recorded in #53. 8.1: done-when is the consent form and protocol, both exist (#18); the missing ethics review is disclosed as a limitation in protocol section 9 and PROJECT_DETAILS 4.3 (#64), not hidden | 80% -> 92% | Ilham MM (in place of Kajanan K) |
| #64 | 29 Nov | [Docs] Ethics: record that no review was done | 8.1 (75%, no change here) | The team has no supervisor or ethics contact, so the "check with the supervisor" placeholders are replaced with the real situation: protocol section 9 (no ethics review requested or done; low-risk study; consent after the sessions, see 11b), checklist item and session-script checkbox removed, PROJECT_DETAILS 4.3 T5-T6 row updated. Docs only | 92% -> 92% | Ilham MM |
| #67 | 29 Nov | [Docs] README: fixes from a fresh-clone run | 9.1 (75%, no change) | Fresh clone of main (ee9bdb7), new Python 3.13 .venv, every README step run in order: full requirements install (about 12 min), offline smoke test, store load n400 (and reload, no duplicates), query (needs a key; works with --fake-llm), demo --fake-llm stops at extraction as documented, UI loads (Chat, Review Queue, Trace Viewer), pytest 380 passed / 4 skipped, all data checks, dev-eval plumbing check and safety cases pass; git status clean after. README now says step 3 needs GEMINI_API_KEY or --fake-llm, the UI needs the venv active and Streamlit asks for an email on first run, and the install time. Not the teammate check 9.1 needs | 92% -> 92% | Ilham MM |
| #73 | 30 Nov | [Portal] Issue reports and escalation status service | portal (no tracker subtask) | services/issues.py: issue_reports and escalation_status tables (ensure_schema only, FKs to users only), report_issue from the Worker's own chat answer with an answer snapshot, my_reports, unsafe-first triage_list, resolve/dismiss with a required reason, list_escalations / set_escalation_status over logs/escalations.jsonl (read-only, keyed on ticket + trace + timestamp); every write audited. 17 tests | 92% -> 92% | Kavibarath S (code), Ilham MM (merge) |
| #74 | 30 Nov | [Portal] Knowledge search service with provenance badges | portal (no tracker subtask) | services/knowledge.py: search (symptom similarity + filters on machine, asset, verification date, root cause/fix text, badge; no category filter), by_machine, record_detail with provenance; "seeded synthetic" vs "reviewer-approved" (with reviewer) badge on every record; read-only, same store the chat answers from. 16 tests | 92% -> 92% | Kavibarath S (code), Ilham MM (merge) |
| #75 | 30 Nov | [Portal] Knowledge, reports and escalation pages | portal (no tracker subtask) | Pages: Knowledge Search (Worker), Approved Knowledge (Reviewer), My Reports (Worker), Issues & Escalations (Reviewer); shared knowledge_view.py; nav entries in app.py (navigation test updated). User text rendered with st.text only. 9 AppTest tests | 92% -> 92% | Kavibarath S (code), Ilham MM (merge) |
| #77 | 30 Nov | [Portal] Demo data and accounts script | portal (no tracker subtask) | scripts/setup_portal_demo.py: portal store from n400 in .local-data/portal-store, portal.sqlite3 in .local-data/portal-demo (separate, guard-compliant), Admin/Reviewer/Worker accounts from environment variables (no defaults, never printed, hashes only), idempotent; README portal section; .local-data/ git-ignored. 8 tests; real run 400 records | 92% -> 92% | Kavibarath S (code), Ilham MM (merge) |
| #78 | 30 Nov | [Portal] Docs: portal section, services, checkpoints, demo script | portal (no tracker subtask) | docs/UI.md portal section (start-up, roles/permissions from rbac.py, pages by role, Implemented / In progress / Planned), docs/UI_API.md knowledge and issues services, docs/Workflow.md checkpoints 2-4 updated (escalation UI, repair feedback stored, issue reports), docs/PORTAL_DEMO_SCRIPT.md; six screenshots of the real pages (Playwright, local portal on the demo store; how the data was made stated in the captions) | 92% -> 92% | Ilham MM (docs and merge) |
| #TBD | 29 Nov | [Portal] Docs: status after #79/#80 | portal (no tracker subtask) | docs/UI.md pages-by-role and status table updated now that submissions, claiming, self-approval block, approve with corrections, Review History and workload are merged (#79, #80); the vertical-slice test is noted as still failing because it calls submissions.submit() with an older signature. Demo script Part 2 note updated. Docs only | 92% -> 92% | Ilham MM |

*Example row:* `| #4 | 22 Nov | [WP1] Repo scaffold and Pydantic schemas | 1.1 (0->100%), 1.2 (0->100%) | Folder structure, .gitignore, schemas | 0% -> 17% | Kavibarath S |` *(delete this example line if you copy it).*
