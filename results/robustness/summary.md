# Pipeline B Robustness & Fault-Injection Summary (Dev Split, Stub LLM)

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
