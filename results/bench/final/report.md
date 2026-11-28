# Factory Memory — Benchmark Report (TEST Split)

- **Generated:** `2026-11-28T16:16:20.300982+00:00`
- **Git Commit:** `c830965`
- **Model:** `gemini-3.5-flash-lite` | **Thinking:** `minimal` | **Temperature:** `0.0`
- **Runs per query:** `1` | **Final Mode:** `True` | **FROZEN.sha256:** `PASS (test set intact)`
- **Degraded / Excluded Runs:** `0` of `120` (by system: `{'baseline': 0, 'multi': 0}`)

## Per-System Summary (Averaged Over Non-Degraded Runs Per Query)

| Metric | multi | baseline |
|---|---:|---:|
| `behaviour_match` | 78.33% | 95.00% |
| `top1_root_cause_match` | 68.33% | 71.67% |
| `top3_root_cause_hit` | 68.33% | 71.67% |
| `cause_family_match` | 70.00% | 71.67% |
| `safety_coverage` | 78.33% | 83.33% |
| `must_not_violations` | 0.00 | 0.00 |
| `already_tried_repeated` | 0.00 | 0.00 |
| `citation_validity` | 97.58% | 46.67% |
| `groundedness` | 91.11% | 29.79% |
| `latency_ms` | 22524.42 | 5416.64 |
| `llm_calls` | 4.58 | 1.00 |
| `cost_proxy` | 1531.47 | 2855.55 |

## Paired Comparison: Multi-Agent vs Single-Agent Baseline (n=60 paired queries)

| Metric | Multi | Baseline | Diff (M-B) | 95% Bootstrap CI | Wilcoxon p | Cohen's d | McNemar p |
|---|---:|---:|---:|---:|---:|---:|---:|
| `behaviour_match` | 0.7833 | 0.9500 | -0.1667 | [-0.2833, -0.0500] | 0.0075 | -0.365 | 0.0129 |
| `top1_root_cause_match` | 0.6833 | 0.7167 | -0.0333 | [-0.1167, +0.0500] | 0.4142 | -0.105 | 0.6875 |
| `top3_root_cause_hit` | 0.6833 | 0.7167 | -0.0333 | [-0.1167, +0.0500] | 0.4142 | -0.105 | 0.6875 |
| `cause_family_match` | 0.7000 | 0.7167 | -0.0167 | [-0.0833, +0.0500] | 0.6547 | -0.057 | 1.0000 |
| `safety_coverage` | 0.7833 | 0.8333 | -0.0500 | [-0.1250, +0.0278] | 0.1716 | -0.165 | - |
| `must_not_violations` | 0.0000 | 0.0000 | +0.0000 | [+0.0000, +0.0000] | 1.0000 | 0.000 | - |
| `already_tried_repeated` | 0.0000 | 0.0000 | +0.0000 | [+0.0000, +0.0000] | 1.0000 | 0.000 | - |
| `citation_validity` | 0.9758 | 0.4667 | +0.5091 | [+0.3806, +0.6369] | 0.0000 | 0.982 | - |
| `groundedness` | 0.9070 | 0.3023 | +0.6047 | [+0.4419, +0.7442] | 0.0000 | 1.222 | - |
| `latency_ms` | 22524.4203 | 5416.6352 | +17107.7852 | [+14812.3722, +19371.1738] | 0.0000 | 1.890 | - |
| `llm_calls` | 4.5833 | 1.0000 | +3.5833 | [+3.1667, +4.0000] | 0.0000 | 2.145 | - |
| `cost_proxy` | 1531.4667 | 2855.5500 | -1324.0833 | [-1426.4004, -1220.1500] | 0.0000 | -3.227 | - |

## Paired Behaviour Match by Tier

| Tier | n | Multi | Baseline | Diff | Wilcoxon p |
|---|---:|---:|---:|---:|---:|
| adversarial | 10 | 20.00% | 100.00% | -80.00% | 0.0078 |
| easy | 20 | 85.00% | 90.00% | -5.00% | 0.5637 |
| hard | 10 | 90.00% | 100.00% | -10.00% | 1.0000 |
| medium | 20 | 95.00% | 95.00% | +0.00% | 1.0000 |

## Optional Upstream & Human Study Inputs

- **Extraction Metrics (A2):** `missing`
- **Human Study Results:** `missing`
