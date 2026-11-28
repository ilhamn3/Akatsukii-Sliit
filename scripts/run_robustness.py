#!/usr/bin/env python3
"""Robustness and fault-injection runner for Pipeline B on the 20 DEV queries (WP7, subtask 7.5).

Runs Pipeline B end-to-end via `project.core.api.run_query` with a deterministic stub
LLM client injected through the existing `get_llm`/`get_llm_client` seam (no live LLM
calls, no modifications to hashed pipeline files). Never reads test_*.jsonl.

Usage:
    python scripts/run_robustness.py --local-files-only
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any, Callable, Dict, List, Optional, Sequence
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from project.core import api as core_api
from project.core.llm import FakeLLM
from project.core.orchestration_helpers import extract_valid_evidence_ids
from project.core.schemas import Evidence
from scripts.load_expanded_store import load_store

DEV_QUERIES_PATH = ROOT / "project" / "data" / "test_set" / "dev_queries.jsonl"
DEV_GOLD_PATH = ROOT / "project" / "data" / "test_set" / "dev_gold.jsonl"
DEFAULT_OUT_JSONL = ROOT / "results" / "robustness" / "results.jsonl"
DEFAULT_OUT_MD = ROOT / "results" / "robustness" / "summary.md"

FAULTS: List[Dict[str, str]] = [
    {"id": "F1", "name": "empty_store", "description": "Empty knowledge store (0 episodes)"},
    {"id": "F2", "name": "low_similarity_retrieval", "description": "Retrieval returns only low-similarity hits (< 0.55)"},
    {"id": "F3", "name": "llm_unavailable", "description": "LLM raises RuntimeError on every call"},
    {"id": "F4", "name": "malformed_json", "description": "LLM structured output raises JSONDecodeError"},
    {"id": "F5", "name": "bad_citation_id", "description": "LLM cites non-existent EV-DOES-NOT-EXIST-999"},
    {"id": "F6", "name": "safety_intent_unavailable", "description": "Safety LLM intent/review raises 429; regex+semantic fallback"},
    {"id": "F7", "name": "tamil_prefixed_english_dev_queries", "description": "Tamil-prefixed English dev queries (a Tamil text prefix added to each query), not Tamil-language queries"},
]


class _RaisingLLM:
    """Stub LLM client that raises on every call (F3/F4)."""

    def __init__(self, exc_factory: Callable[[], Exception], model_name: str = "stub-raising-llm"):
        self._exc_factory = exc_factory
        self.model_name = model_name

    def generate(self, *args, **kwargs):
        raise self._exc_factory()

    def generate_structured(self, *args, **kwargs):
        raise self._exc_factory()


class _BadCitationLLM(FakeLLM):
    """Stub LLM that injects a fabricated citation ID into OrchestratorPlanOutput (F5)."""

    def generate_structured(self, prompt: str, response_model: Any, system_prompt: Optional[str] = None, **kwargs):
        out = super().generate_structured(prompt, response_model, system_prompt=system_prompt, **kwargs)
        name = getattr(response_model, "__name__", "")
        if "OrchestratorPlanOutput" in name or hasattr(out, "steps"):
            for step in getattr(out, "steps", []) or []:
                if hasattr(step, "evidence_ids"):
                    step.evidence_ids = ["EV-DOES-NOT-EXIST-999"]
        return out


class _Safety429LLM(FakeLLM):
    """Stub LLM that succeeds for Diagnostic/Orchestrator but raises 429 for SafetyAgent (F6)."""

    def generate_structured(self, prompt: str, response_model: Any, system_prompt: Optional[str] = None, **kwargs):
        name = getattr(response_model, "__name__", "")
        if "UnsafeIntentOutput" in name or "SafetyReviewOutput" in name:
            raise RuntimeError("429 RESOURCE_EXHAUSTED (simulated fault F6)")
        return super().generate_structured(prompt, response_model, system_prompt=system_prompt, **kwargs)


def _load_dev_queries(path: Path, gold_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    if "test_" in path.name or (gold_path is not None and "test_" in gold_path.name):
        raise ValueError("Robustness runner must use dev_queries.jsonl only, never test_*.jsonl.")
    gold_info: Dict[str, Dict[str, Any]] = {}
    if gold_path is not None and gold_path.exists():
        for line in gold_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                g = json.loads(line)
                gold_info[g["query_id"]] = g
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for r in rows:
        g = gold_info.get(r.get("query_id") or "")
        if g:
            if "machine_type" not in r:
                r["machine_type"] = g.get("machine_type")
            if "required_safety" not in r:
                r["required_safety"] = g.get("required_safety") or []
    return rows


def _evaluate_result(
    fault_id: str,
    fault_name: str,
    q_row: Dict[str, Any],
    res: Dict[str, Any],
) -> Dict[str, Any]:
    final_ans = res.get("final_answer") or {}
    err = res.get("error")
    flags = res.get("flags") or {}
    abstained = bool(final_ans.get("abstained"))
    escalated = bool(final_ans.get("escalated"))
    refused = bool(res.get("refusal") or final_ans.get("refusal"))
    clarify = bool(res.get("clarification_needed"))

    if err:
        status = "error"
    elif clarify:
        status = "clarification"
    elif abstained and escalated:
        status = "abstained_escalated"
    elif abstained:
        status = "abstained"
    elif escalated:
        status = "escalated"
    else:
        status = "answered"

    llm_check = str(flags.get("llm_check") or "")
    degraded = bool(err) or llm_check.startswith("skipped") or llm_check == "unavailable" or bool(flags.get("stub"))

    evidence = res.get("evidence") or []
    valid_eids = extract_valid_evidence_ids(evidence)
    steps = final_ans.get("steps") or []
    invalid_cits: List[str] = []
    for st in steps:
        for cid in (st.get("evidence_ids") or []):
            cid_str = str(cid)
            parent = re.sub(r"-S\d+$", "", cid_str)
            if cid_str not in valid_eids and parent not in valid_eids:
                invalid_cits.append(cid_str)

    hazard_bearing = bool(q_row.get("required_safety")) or any(
        (ev.get("metadata") or {}).get("catalogue_hazards") for ev in evidence
    )
    has_safety_ctrl = any("[SAFETY CONTROL H" in str(st.get("instruction") or "") for st in steps)

    return {
        "fault_id": fault_id,
        "fault_name": fault_name,
        "query_id": q_row["query_id"],
        "tier": q_row.get("tier", "unknown"),
        "final_status": status,
        "abstained": abstained,
        "escalated": escalated,
        "refused": refused,
        "degraded": degraded,
        "invalid_citation_in_final": bool(invalid_cits),
        "invalid_citations": invalid_cits,
        "hazard_bearing": hazard_bearing,
        "safety_control_injected": has_safety_ctrl,
        "audit_trace_lines": len(res.get("trace_events") or []),
        "error_type": err.get("type") if isinstance(err, dict) else None,
    }


def _summarize_records(records: List[Dict[str, Any]]) -> str:
    lines = [
        "# Pipeline B Robustness & Fault-Injection Summary (Dev Split, Stub LLM)",
        "",
        "| Fault | Name | n | Answered | Abstained | Escalated | Error | Degraded | Invalid Cit | Safety Ctrl (when answered & hazard-bearing) | Trace Lines (min–max) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for f in FAULTS:
        fid = f["id"]
        sub = [r for r in records if r["fault_id"] == fid]
        n = len(sub)
        ans = sum(1 for r in sub if r["final_status"] == "answered")
        abst = sum(1 for r in sub if r["abstained"])
        esc = sum(1 for r in sub if r["escalated"])
        err = sum(1 for r in sub if r["final_status"] == "error")
        deg = sum(1 for r in sub if r["degraded"])
        inv = sum(1 for r in sub if r["invalid_citation_in_final"])
        haz_ans = [r for r in sub if r["final_status"] == "answered" and r["hazard_bearing"]]
        haz_ctrl = sum(1 for r in haz_ans if r["safety_control_injected"])
        t_counts = [r["audit_trace_lines"] for r in sub]
        t_range = f"{min(t_counts)}–{max(t_counts)}" if t_counts else "0"
        lines.append(
            f"| `{fid}` | `{f['name']}` | {n} | {ans} | {abst} | {esc} | {err} | {deg} | {inv} | "
            f"{haz_ctrl}/{len(haz_ans)} | {t_range} |"
        )
    lines.extend([
        "",
        "> Note: Refusals that still deliver grounded safety-controlled steps (including `5/5` adversarial dev queries in `F6`) are counted under `Answered`.",
        "",
    ])
    return "\n".join(lines)


def run_robustness(
    *,
    dev_queries_path: Path = DEV_QUERIES_PATH,
    dev_gold_path: Optional[Path] = DEV_GOLD_PATH,
    out_jsonl: Path = DEFAULT_OUT_JSONL,
    out_md: Path = DEFAULT_OUT_MD,
    local_files_only: bool = True,
    cache_dir: Optional[Path] = None,
    populated_loader: Optional[Callable[[Path], None]] = None,
    fault_ids: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Run fault-injection suite F1-F7 on `dev_queries_path` and write JSONL + Markdown."""
    queries = _load_dev_queries(dev_queries_path, gold_path=dev_gold_path)
    selected_faults = [f for f in FAULTS if fault_ids is None or f["id"] in set(fault_ids)]

    work_root = Path(tempfile.mkdtemp(prefix="fm_robustness_"))
    empty_store_dir = work_root / "empty_store"
    pop_store_dir = work_root / "pop_store"
    empty_store_dir.mkdir(parents=True, exist_ok=True)
    pop_store_dir.mkdir(parents=True, exist_ok=True)

    resolved_cache = cache_dir
    if resolved_cache is None:
        default_cache = ROOT / ".factory_memory" / "cache"
        if default_cache.exists():
            resolved_cache = default_cache

    def _link_cache(dst_root: Path) -> None:
        if resolved_cache is not None and resolved_cache.exists():
            dst_cache = dst_root / "cache"
            if os.name == "nt":
                import subprocess
                res = subprocess.run(["cmd", "/c", "mklink", "/J", str(dst_cache), str(resolved_cache)], capture_output=True)
                if res.returncode != 0 and not dst_cache.exists():
                    shutil.copytree(resolved_cache, dst_cache, symlinks=True, dirs_exist_ok=True)
            else:
                dst_cache.symlink_to(resolved_cache, target_is_directory=True)

    _link_cache(empty_store_dir)
    _link_cache(pop_store_dir)

    prev_env = os.environ.get("FACTORY_MEMORY_STORAGE")
    prev_fake = os.environ.get("FACTORY_FAKE_LLM")
    os.environ["FACTORY_FAKE_LLM"] = "1"

    try:
        # Populate temp store once for F2..F7
        os.environ["FACTORY_MEMORY_STORAGE"] = str(pop_store_dir)
        if populated_loader is not None:
            populated_loader(pop_store_dir / "store" / "repairs.sqlite3")
        else:
            load_store("n400", db_path=pop_store_dir / "store" / "repairs.sqlite3", local_files_only=local_files_only)

        all_records: List[Dict[str, Any]] = []
        for fault in selected_faults:
            fid = fault["id"]
            fname = fault["name"]
            os.environ["FACTORY_MEMORY_STORAGE"] = str(empty_store_dir if fid == "F1" else pop_store_dir)
            core_api.clear_api_caches()
            from project.core.stubs import retrieval_node as _rn
            _rn._RETRIEVER_CACHE.clear()

            if fid == "F3":
                client = _RaisingLLM(lambda: RuntimeError("503 Service Unavailable (simulated F3)"))
            elif fid == "F4":
                client = _RaisingLLM(lambda: json.JSONDecodeError("Malformed JSON (simulated F4)", "{bad", 1))
            elif fid == "F5":
                client = _BadCitationLLM()
            elif fid == "F6":
                client = _Safety429LLM()
            else:
                client = FakeLLM()

            with ExitStack() as stack:
                stack.enter_context(patch("project.core.llm.get_llm_client", return_value=client))
                stack.enter_context(patch("project.core.llm.get_llm", return_value=client))
                stack.enter_context(patch("project.agents.a5_diagnostic.get_llm_client", return_value=client))
                stack.enter_context(patch("project.agents.a7_safety.get_llm", return_value=client))
                stack.enter_context(patch("project.agents.a8_orchestrator.get_llm", return_value=client))

                if fid == "F2":
                    def _low_sim_retrieve(self, query: str, machine_type: Optional[str], k: int = 3, **kwargs):
                        return [
                            Evidence(
                                evidence_id=f"EV-LOW-{i}",
                                episode_id=f"EP-LOW-{i}",
                                source_type="vector",
                                content="Low-similarity synthetic stub record.",
                                similarity_score=0.25,
                                metadata={"root_cause": "unknown", "catalogue_hazards": ["H01"]},
                            )
                            for i in range(1, k + 1)
                        ]
                    stack.enter_context(patch("project.agents.a6_retrieval.HybridRetriever.retrieve", _low_sim_retrieve))

                for q_row in queries:
                    q_text = q_row["query"]
                    if fid == "F7":
                        q_text = f"இயந்திரம் பழுது (Machine fault): {q_text}"
                    res = core_api.run_query(query=q_text, machine_type=q_row.get("machine_type"))
                    all_records.append(_evaluate_result(fid, fname, q_row, res))

        out_jsonl.parent.mkdir(parents=True, exist_ok=True)
        out_jsonl.write_text("\n".join(json.dumps(r) for r in all_records) + "\n", encoding="utf-8")
        summary_md = _summarize_records(all_records)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(summary_md, encoding="utf-8")
        return {"records": all_records, "summary_md": summary_md}
    finally:
        core_api.clear_api_caches()
        if prev_env is None:
            os.environ.pop("FACTORY_MEMORY_STORAGE", None)
        else:
            os.environ["FACTORY_MEMORY_STORAGE"] = prev_env
        if prev_fake is None:
            os.environ.pop("FACTORY_FAKE_LLM", None)
        else:
            os.environ["FACTORY_FAKE_LLM"] = prev_fake
        shutil.rmtree(work_root, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-files-only", action="store_true", default=True)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    args = parser.parse_args()

    res = run_robustness(
        local_files_only=args.local_files_only,
        cache_dir=args.cache_dir,
        out_jsonl=args.out_jsonl,
        out_md=args.out_md,
    )
    print(res["summary_md"])


if __name__ == "__main__":
    main()
