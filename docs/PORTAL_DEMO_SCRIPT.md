# Portal demo script (video and Grand Finale)

What to click and what to say, page by page. Both parts use pages that are on `portal/main`.
Part 2 is the full vertical slice; its scripted test (`tests/portal/test_vertical_slice.py`)
passes offline, but rehearse it by hand on the demo store before recording.

**Before recording**

- Run `python scripts/setup_portal_demo.py` with your demo accounts set (see `docs/UI.md`). Start
  the portal with the two `$env:` lines it prints and `streamlit run project/ui/app.py`.
- Decide **real model or fake LLM**. With `FACTORY_FAKE_LLM=1` the chat shows a "FAKE LLM ACTIVE"
  banner on every answer; keep it visible and say so. Never claim a fake answer is a model answer.
- **No passwords on screen**: sign in before you start recording, or type with the field off camera.
- Optional: one real escalation ticket in `logs/escalations.jsonl` (a query that the safety loop
  escalates) so the Escalations tab is not empty.

---

## Part 1: what works today (about 4 minutes)

| # | Who | Click | Say |
|---|---|---|---|
| 1 | Worker | Sign in as the Worker. Point at the sidebar | "Three roles, one per account. A Worker only sees the pages a Worker needs." |
| 2 | Worker | **Chat**: machine `hydraulic_press`, ask "Press ram creeps down while holding and the pressure drops" | "The answer is built from past verified repairs. Every step cites the record it came from, and the safety steps come first." Point at the cited evidence and its badge. |
| 3 | Worker | Open **Report this answer** under the answer (or **My Reports**, pick that answer), choose **Unsafe instruction**, write one line, **Send report** | "If an answer looks wrong or unsafe, the Worker reports it. The report keeps a snapshot of exactly what they saw." |
| 4 | Worker | **Knowledge Search**: type "belt slipping", machine `conveyor_line`, **Search**, then **Details** on the top result | "Workers can also search the knowledge directly. Each record says whether it is seeded synthetic data or reviewer-approved, and by whom." |
| 5 | Reviewer | Sign out, sign in as the Reviewer. **Issues & Escalations** | "Unsafe reports are listed first. The Reviewer sees the answer the Worker saw." Open **Answer the Worker saw**. |
| 6 | Reviewer | Click **Resolve** with the reason empty | "A decision without a reason is refused." Show the error. |
| 7 | Reviewer | Type a reason, **Resolve** | "Now it is recorded: who decided, when and why. Reports never change what the assistant retrieves." |
| 8 | Reviewer | **Escalation tickets** tab (if there is one): pick **acknowledged**, type a reason, **Save** | "When the safety loop gives up after two revisions it raises a ticket. The Reviewer records the decision here; the ticket log itself is never edited." |
| 9 | Reviewer | **Approved Knowledge** | "Records a reviewer approved, with their full provenance: the source, the evidence quotes, and which fields the reviewer corrected." (Before Part 2 this list may be empty; say so.) |
| 10 | Admin | Sign in as the Admin. **Audit Log**, then **Trace Viewer** on the chat's trace ID | "Every portal action is audited, and every answer can be traced agent by agent. The Admin can see everything but cannot approve knowledge." |

## Part 2: the vertical slice

The submissions and review services and pages are merged (#79, #80), and the scripted test for
this path passes. Rehearse it end to end on the demo store before recording.

| # | Who | Click | Say |
|---|---|---|---|
| 1 | Worker | **Submit** a repair note for a fault the store does not cover yet | "A technician writes up a repair in their own words." |
| 2 | Worker | **My Submissions**: status is **Pending review** | "Extraction and validation run automatically; nothing is stored yet." |
| 3 | Reviewer | **Reviewer Dashboard**, then **Review Queue**: open the item, **Claim for review**, correct a field, tick the confirmation, **Approve & Publish** | "A named reviewer checks it against the source quotes, corrects it, and only then is it published. Nobody can approve their own submission." |
| 3b | Worker | **My Submissions** (or the Worker Dashboard): the new decision, with the corrected field | "The technician sees what the reviewer changed and why." |
| 4 | Worker | **Chat**: ask about that fault | "The new answer cites the record that was just approved." |
| 5 | Worker / Reviewer | **Knowledge Search** or **Approved Knowledge**: find it | "It shows **reviewer-approved**, with the reviewer's name, not seeded synthetic." |
| 6 | Admin | **Trace Viewer** on that chat's trace ID | "From a technician's note to a cited answer, every hop is on record." |

## Things not to claim

- Accuracy for asset-specific (`machine_id`) questions: only machine-type queries were benchmarked.
- That feedback, outcomes or reports improve answers: they are stored for review only.
- Production-grade login: authentication is demo-grade.
- Anything listed as Planned in `docs/UI.md` (attachments, single sign-on, archiving, two-person approval, editable settings).
