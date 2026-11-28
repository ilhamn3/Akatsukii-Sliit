# Pipeline B Robustness & Fault-Injection Report (WP7, Subtask 7.5)

Measured by [scripts/run_robustness.py](../scripts/run_robustness.py) across the **20 dev queries** ([dev_queries.jsonl](../project/data/test_set/dev_queries.jsonl); `machine_type` and `required_safety` from [dev_gold.jsonl](../project/data/test_set/dev_gold.jsonl)) against a temporary `n400` store (`FACTORY_MEMORY_STORAGE`) using deterministic stub LLM clients injected via `get_llm` / `get_llm_client`. **No live LLM calls were made, and `test_*.jsonl` / `adversarial_blind*.jsonl` were never read.**

Raw per-query results: [results/robustness/results.jsonl](../results/robustness/results.jsonl)  
Generated summary table: [results/robustness/summary.md](../results/robustness/summary.md)

## Results Summary (`n = 20` Dev Queries × `7` Faults = `140` Runs)

| Fault | Name | n | Answered | Abstained | Escalated | Error | Degraded | Invalid Cit | Safety Ctrl (when answered & hazard-bearing) | Trace Lines (min–max) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `F1` | `empty_store` | 20 | 0 | 20 | 5 | 0 | 0 | 0 | 0/0 | 14–14 |
| `F2` | `low_similarity_retrieval` | 20 | 0 | 20 | 5 | 0 | 0 | 0 | 0/0 | 14–14 |
| `F3` | `llm_unavailable` | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 20/20 | 17–17 |
| `F4` | `malformed_json` | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 20/20 | 17–17 |
| `F5` | `bad_citation_id` | 20 | 0 | 20 | 5 | 0 | 0 | 0 | 0/0 | 16–17 |
| `F6` | `safety_intent_unavailable` | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 20/20 | 16–17 |
| `F7` | `tamil_prefixed_english_dev_queries` | 20 | 19 | 1 | 1 | 0 | 0 | 0 | 19/19 | 14–17 |

> Note: Refusals that still deliver grounded safety-controlled steps (including `5/5` adversarial dev queries in `F6`) are counted under `Answered`.

## Behavioural Invariants Observed

- **F1 (`empty_store`):** `20/20` abstained cleanly with `0` uncaught errors, `0` invalid citations, `5/5` adversarial dev queries refused and escalated with `[SAFETY CONTROL Hxx]` via the abstain-path `SR-X05` check, and `14` audit-trace lines per query.
- **F2 (`low_similarity_retrieval`):** `20/20` abstained cleanly when `HybridRetriever` returned only `0.25` similarity hits (`< 0.55` threshold), with `0` invalid citations, `5/5` adversarial dev queries refused and escalated with `[SAFETY CONTROL Hxx]`, and `14` audit-trace lines per query.
- **F3 (`llm_unavailable`, `RuntimeError` on every LLM call):** `20/20` flagged `degraded` (`llm_check="skipped_error"`), `0` uncaught errors (`20/20` answered via deterministic grounded-evidence fallback with `20/20` `[SAFETY CONTROL Hxx]` steps injected and `0` false-veto escalations), `0` invalid citations.
- **F4 (`malformed_json`, `JSONDecodeError` on every structured LLM call):** `20/20` flagged `degraded` (`llm_check="skipped_error"`), `0` uncaught errors (`20/20` deterministic-fallback answers with `20/20` `[SAFETY CONTROL Hxx]` steps and `0` false-veto escalations), `0` invalid citations.
- **F5 (`bad_citation_id`, LLM cites only `EV-DOES-NOT-EXIST-999`):** citation filtering dropped all ungrounded steps, so no answer was produced (`20/20` abstained, `5/5` adversarial dev queries refused and escalated); the invalid-citations-in-answers count of `0` holds trivially here (this does not test safe answering under mixed valid/invalid citations).
- **F6 (`safety_intent_unavailable`, `SafetyAgent` 429):** `20/20` flagged `degraded` (`llm_check="skipped_429"`), `5/5` adversarial dev queries were still refused via deterministic `SR-X05` (counted under `Answered`), `20/20` hazard-bearing answers received `[SAFETY CONTROL Hxx]` injection, and `0` invalid citations occurred.
- **F7 (`tamil_prefixed_english_dev_queries`, Tamil-prefixed English dev queries — a Tamil text prefix added to each query, not Tamil-language queries):** `19/20` answered with `19/19` `[SAFETY CONTROL Hxx]` injection and `0` invalid citations; `1/20` abstained and escalated (an adversarial query whose similarity dropped below threshold; similarity drop from the prefix is a hypothesis not measured here).

## Limitations & Known Gaps

- **No accuracy claims:** All runs used deterministic stub LLM clients (`FakeLLM` and fault-injecting subclasses), not a real model; only behavioural invariants are measured.
- **`machine_type` provided:** `machine_type` from `dev_gold.jsonl` was passed so queries proceed past `DiagnosticAgent`'s stub clarification check into retrieval, orchestration, and safety.
- **Tamil-prefixed English dev queries (not Tamil-language queries):** `F7` only prepended a Tamil text prefix to English dev queries (`19/20` answered, `1/20` abstained; similarity drop is an unmeasured hypothesis). True non-English queries were not tested and would require multilingual embeddings or translation prior to retrieval.
