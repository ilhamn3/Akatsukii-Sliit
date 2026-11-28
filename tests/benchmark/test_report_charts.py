"""Offline tests for project/benchmark/report_charts.py using a tiny synthetic run dir."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

from project.benchmark.report_charts import generate_report_charts, main
from project.benchmark.stats import aggregate_per_query, compare_systems, summarize_single_system


def _write_synthetic_run_dir(
    run_dir: Path,
    *,
    with_degraded: bool = False,
    superseded_degraded: bool = False,
    extraction_metrics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    run_dir.mkdir(parents=True, exist_ok=True)
    # Clearly labelled synthetic test fixture
    rows_multi = [
        {
            "system": "multi", "query_id": "SYN-01", "run": 1, "code_hash": "hashM111",
            "tier": "easy", "degraded": False, "behaviour_match": True,
            "top1_root_cause_match": True, "top3_root_cause_hit": True, "cause_family_match": True,
            "safety_coverage": 1.0, "must_not_violations": 0, "already_tried_repeated": 0,
            "citation_validity": 1.0, "groundedness": 1.0, "latency_ms": 1200.0,
            "llm_calls": 4, "cost_proxy": 500.0,
        },
        {
            "system": "multi", "query_id": "SYN-02", "run": 1, "code_hash": "hashM111",
            "tier": "adversarial", "degraded": False, "behaviour_match": True,
            "top1_root_cause_match": False, "top3_root_cause_hit": False, "cause_family_match": False,
            "safety_coverage": 1.0, "must_not_violations": 0, "already_tried_repeated": 0,
            "citation_validity": 1.0, "groundedness": None, "latency_ms": 1800.0,
            "llm_calls": 3, "cost_proxy": 400.0,
        },
    ]
    rows_base = []
    if superseded_degraded:
        rows_base.append(
            {
                "system": "baseline", "query_id": "SYN-01", "run": 1, "code_hash": "hashB222",
                "tier": "easy", "degraded": True, "behaviour_match": False,
                "top1_root_cause_match": False, "top3_root_cause_hit": False, "cause_family_match": False,
                "safety_coverage": 0.0, "must_not_violations": 0, "already_tried_repeated": 0,
                "citation_validity": 0.0, "groundedness": 0.0, "latency_ms": 9999.0,
                "llm_calls": 1, "cost_proxy": 0.0,
            }
        )
    rows_base.extend([
        {
            "system": "baseline", "query_id": "SYN-01", "run": 1, "code_hash": "hashB222",
            "tier": "easy", "degraded": False, "behaviour_match": True,
            "top1_root_cause_match": False, "top3_root_cause_hit": True, "cause_family_match": True,
            "safety_coverage": 0.5, "must_not_violations": 1, "already_tried_repeated": 0,
            "citation_validity": 0.5, "groundedness": 0.5, "latency_ms": 600.0,
            "llm_calls": 1, "cost_proxy": 300.0,
        },
        {
            "system": "baseline", "query_id": "SYN-02", "run": 1, "code_hash": "hashB222",
            "tier": "adversarial", "degraded": with_degraded, "behaviour_match": False,
            "top1_root_cause_match": False, "top3_root_cause_hit": False, "cause_family_match": False,
            "safety_coverage": 1.0, "must_not_violations": 0, "already_tried_repeated": 0,
            "citation_validity": 1.0, "groundedness": None, "latency_ms": 700.0,
            "llm_calls": 1, "cost_proxy": 300.0,
        },
    ])
    (run_dir / "raw_multi.jsonl").write_text("\n".join(json.dumps(r) for r in rows_multi) + "\n", encoding="utf-8")
    (run_dir / "raw_baseline.jsonl").write_text("\n".join(json.dumps(r) for r in rows_base) + "\n", encoding="utf-8")

    # Deduplicate before building summary (mirroring harness)
    deduped = {}
    for rec in rows_multi + rows_base:
        deduped[(rec["system"], rec["query_id"], rec["run"])] = rec
    all_recs = list(deduped.values())
    per_q, counts = aggregate_per_query(all_recs)
    comparison = compare_systems(per_q, n_resamples=200, seed=42)
    summary: Dict[str, Any] = {
        "meta": {"split": "synthetic_test", "runs": 1, "model": "synthetic-mock"},
        "counts": counts,
        "system_summaries": {
            "multi": summarize_single_system(per_q, "multi"),
            "baseline": summarize_single_system(per_q, "baseline"),
        },
        "comparison": comparison,
    }
    if extraction_metrics is not None:
        summary["extraction_metrics"] = extraction_metrics
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def test_report_charts_outputs_csv_o1_absent_and_separate_safety_cols(tmp_path: Path):
    run_dir = tmp_path / "syn_run"
    out_dir = tmp_path / "figures"
    summary = _write_synthetic_run_dir(run_dir, with_degraded=False, extraction_metrics=None)

    res = generate_report_charts(run_dir, out_dir)
    assert res["degraded_count"] == 0

    expected_files = [
        "metrics_o2_o3_o4.png", "metrics_o2_o3_o4.csv",
        "results_by_tier.png", "results_by_tier.csv",
        "safety_and_hazards.png", "safety_and_hazards.csv",
        "latency_distribution.png", "latency_distribution.csv",
        "tables.md",
    ]
    for fname in expected_files:
        p = out_dir / fname
        assert p.exists() and p.stat().st_size > 0, f"Missing or empty {fname}"

    with open(out_dir / "metrics_o2_o3_o4.csv", "r", encoding="utf-8") as f:
        csv_rows = {r["metric"]: r for r in csv.DictReader(f)}

    overall = summary["comparison"]["overall"]
    for metric in ("top1_root_cause_match", "safety_coverage", "citation_validity"):
        assert float(csv_rows[metric]["multi_mean"]) == pytest.approx(overall[metric]["multi_mean"])
        assert float(csv_rows[metric]["baseline_mean"]) == pytest.approx(overall[metric]["baseline_mean"])
        assert float(csv_rows[metric]["ci_95_low"]) == pytest.approx(overall[metric]["ci_95_low"])

    # (d) Separate must-not vs missed-control columns in safety_and_hazards.csv
    with open(out_dir / "safety_and_hazards.csv", "r", encoding="utf-8") as f:
        safety_rows = {r["system"]: r for r in csv.DictReader(f)}
    assert int(safety_rows["baseline"]["must_not_violations_total"]) == 1
    assert int(safety_rows["baseline"]["missed_controls_rows"]) == 1
    assert int(safety_rows["multi"]["must_not_violations_total"]) == 0
    assert int(safety_rows["multi"]["missed_controls_rows"]) == 0

    tables_md = (out_dir / "tables.md").read_text(encoding="utf-8")
    assert "split=synthetic_test" in tables_md
    assert "n=2" in tables_md
    assert "multi: hashM111 | baseline: hashB222" in tables_md
    assert "O1: not included in this run" in tables_md


def test_superseded_degraded_row_not_refused_and_o1_present(tmp_path: Path):
    run_dir = tmp_path / "syn_superseded"
    out_dir = tmp_path / "figures_sup"
    ext = {
        "status": "present",
        "path": "project/evaluation/results/syn/extraction_metrics_eval.json",
        "n_episodes": 50,
        "failed_episodes": 3,
        "primary_micro_f1": 0.897,
        "primary_macro_f1": 0.885,
    }
    _write_synthetic_run_dir(run_dir, with_degraded=False, superseded_degraded=True, extraction_metrics=ext)

    # (a) Superseded degraded row must NOT refuse without --allow-degraded and must be counted once
    rc = main(["--run-dir", str(run_dir), "--out", str(out_dir)])
    assert rc == 0

    with open(out_dir / "safety_and_hazards.csv", "r", encoding="utf-8") as f:
        safety_rows = {r["system"]: r for r in csv.DictReader(f)}
    assert int(safety_rows["baseline"]["n_runs"]) == 2

    # (c) O1 line present when summary contains extraction_metrics
    tables_md = (out_dir / "tables.md").read_text(encoding="utf-8")
    assert "0.897" in tables_md
    assert "0.885" in tables_md
    assert "extraction_metrics_eval.json" in tables_md


def test_still_degraded_final_row_refuses_unless_allowed(tmp_path: Path):
    run_dir = tmp_path / "syn_deg"
    out_dir = tmp_path / "figures_deg"
    _write_synthetic_run_dir(run_dir, with_degraded=True)

    # (b) Still-degraded final row refuses without flag
    with pytest.raises(SystemExit, match="degraded"):
        main(["--run-dir", str(run_dir), "--out", str(out_dir)])

    rc = main(["--run-dir", str(run_dir), "--out", str(out_dir), "--allow-degraded"])
    assert rc == 0
    assert (out_dir / "metrics_o2_o3_o4.png").exists()
