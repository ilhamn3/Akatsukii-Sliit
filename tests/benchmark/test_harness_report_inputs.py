"""Tests for optional extraction JSON and human study CSV ingestion in project.benchmark.harness."""

from __future__ import annotations

import json
from pathlib import Path

from project.benchmark import harness


def test_load_optional_extraction_relative_and_external(tmp_path: Path):
    # Relative path inside repo
    rel_ext = Path("project/evaluation/results/2026-11-27_eval_groq-gpt-oss-120b_v5/extraction_metrics_eval_extraction_v5.json")
    info = harness._load_optional_extraction(rel_ext)
    assert info["status"] == "present"
    assert info["path"] == "project/evaluation/results/2026-11-27_eval_groq-gpt-oss-120b_v5/extraction_metrics_eval_extraction_v5.json"
    assert info["n_episodes"] == 50
    assert info["primary_macro_f1"] == 0.8971
    assert info["primary_micro_f1"] == 0.8968
    assert info["failed_episodes"] == 0

    # External path outside ROOT
    ext_file = tmp_path / "ext.json"
    ext_file.write_text(
        json.dumps({
            "n_episodes": 12,
            "primary": {"macro_f1": 0.81, "micro": {"f1": 0.83}},
            "exact_match": {"macro_f1": 0.60},
            "failed_episodes": ["EP-1", "EP-2"],
        }),
        encoding="utf-8",
    )
    ext_info = harness._load_optional_extraction(ext_file)
    assert ext_info["status"] == "present"
    assert ext_info["n_episodes"] == 12
    assert ext_info["primary_macro_f1"] == 0.81
    assert ext_info["primary_micro_f1"] == 0.83
    assert ext_info["failed_episodes"] == 2

    # Auto-discovery when None
    auto_info = harness._load_optional_extraction(None)
    assert auto_info["status"] == "present"
    assert "extraction_metrics_eval" in auto_info["path"]


def test_load_optional_human_study_relative_bom_and_auto(tmp_path: Path):
    rel_csv = Path("project/human_study/results/diagnosis_results.csv")
    info = harness._load_optional_human_study(rel_csv)
    assert info["status"] == "present"
    assert info["path"] == "project/human_study/results/diagnosis_results.csv"
    assert info["n_rows"] == 60
    assert info["participants"] == ["P01", "P03", "P04", "P05", "P06"]
    assert "timed_out_count" in info

    # External BOM CSV
    bom_csv = tmp_path / "human.csv"
    bom_csv.write_bytes(
        "\ufeffparticipant_code,query_id,timed_out\nP01,TQ-01,no\nP02,TQ-02,yes\n".encode("utf-8")
    )
    ext_info = harness._load_optional_human_study(bom_csv)
    assert ext_info["status"] == "present"
    assert ext_info["n_rows"] == 2
    assert ext_info["participants"] == ["P01", "P02"]
    assert ext_info["timed_out_count"] == 1

    # Auto-discovery when None
    auto_info = harness._load_optional_human_study(None)
    assert auto_info["status"] == "present"
    assert auto_info["path"] == "project/human_study/results/diagnosis_results.csv"


def test_harness_main_and_resume_populate_report_inputs(tmp_path: Path):
    out_dir = tmp_path / "bench_out"
    ext_rel = "project/evaluation/results/2026-11-27_eval_groq-gpt-oss-120b_v5/extraction_metrics_eval_extraction_v5.json"
    human_rel = "project/human_study/results/diagnosis_results.csv"
    base_args = [
        "--system", "baseline",
        "--split", "dev",
        "--limit", "1",
        "--fake-llm",
        "--out", str(out_dir),
        "--extraction-json", ext_rel,
        "--human-csv", human_rel,
    ]
    assert harness.main(base_args) == 0
    # Re-run with --resume (all pairs cached)
    assert harness.main(base_args + ["--resume"]) == 0

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["extraction_metrics"]["status"] == "present"
    assert summary["extraction_metrics"]["primary_micro_f1"] == 0.8968
    assert summary["extraction_metrics"]["primary_macro_f1"] == 0.8971
    assert summary["extraction_metrics"]["n_episodes"] == 50
    assert summary["extraction_metrics"]["failed_episodes"] == 0

    assert summary["human_study"]["status"] == "present"
    assert summary["human_study"]["n_rows"] == 60
    assert summary["human_study"]["participants"] == ["P01", "P03", "P04", "P05", "P06"]

    report_md = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "missing" not in report_md.split("## Optional Upstream & Human Study Inputs")[1].lower()
    assert "primary micro F1=0.8968" in report_md
    assert "project/human_study/results/diagnosis_results.csv" in report_md
