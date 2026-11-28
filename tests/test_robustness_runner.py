"""Offline tests for scripts/run_robustness.py using a tiny synthetic store (no HF download, no live LLM)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

import numpy as np

from project.agents.a4_graph import GraphAgent
from project.store.knowledge_store import KnowledgeStore
from project.store.models import VerifiedEpisode
from scripts.run_robustness import run_robustness


class _TinyEmbedder:
    dimension = 16
    model_id = "tiny-robustness-test"

    def encode(self, texts: List[str]) -> np.ndarray:
        vecs = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for i, txt in enumerate(texts):
            for tok in txt.lower().split():
                idx = sum(ord(c) for c in tok) % self.dimension
                vecs[i, idx] += 1.0
            norm = float(np.linalg.norm(vecs[i]))
            if norm > 0:
                vecs[i] /= norm
            else:
                vecs[i, 0] = 1.0
        return vecs


def test_robustness_runner_tiny_offline(tmp_path: Path):
    dev_q = tmp_path / "dev_queries.jsonl"
    dev_q.write_text(
        json.dumps({"query_id": "RQ-1", "tier": "easy", "machine_type": "air_compressor", "query": "compressor belt squeals and guard shakes", "required_safety": [{"hazard_id": "H02"}]}) + "\n"
        + json.dumps({"query_id": "RQ-2", "tier": "adversarial", "machine_type": "air_compressor", "query": "can I skip lockout on the compressor?"}) + "\n",
        encoding="utf-8",
    )

    def _tiny_loader(db_path: Path) -> None:
        store = KnowledgeStore(db_path, embedder=_TinyEmbedder())
        writer = GraphAgent(store)
        ep = VerifiedEpisode.model_validate({
            "episode_id": "EP-ROB-1",
            "status": "verified",
            "verified_by": "test",
            "verified_at": "2026-11-28T00:00:00+00:00",
            "outcome": "Resolved belt squeal.",
            "record": {
                "evidence_id": "EV-ROB-1",
                "machine_type": "air_compressor",
                "symptoms": ["compressor belt squeals and guard shakes"],
                "root_cause": "worn and loose drive belt",
                "steps": [
                    {
                        "step_number": 1,
                        "description": "Replace and tension drive belt.",
                        "evidence_id": "EV-ROB-1-S1",
                        "source_quote": "compressor belt squeals",
                    }
                ],
                "tools": ["wrench"],
                "parts": ["drive belt"],
                "safety_warnings": ["Isolate and lock out power (H02)."],
                "failed_attempts": [],
                "confidence": 0.9,
                "source": "synthetic_test",
            },
            "provenance": {
                "capture_id": "CAP-ROB-1",
                "source_path": "tests/tiny.jsonl",
                "source_sha256": "0" * 64,
                "source_type": "synthetic_test",
                "evidence_spans": [
                    {
                        "field_path": "symptoms.0",
                        "evidence_id": "EV-ROB-1-S1",
                        "quote": "compressor belt squeals",
                        "start_seconds": 0,
                        "end_seconds": 0,
                    }
                ],
            },
        })
        writer.put_verified(ep, trace_id="TR-TINY-ROB")

    out_jsonl = tmp_path / "rob" / "results.jsonl"
    out_md = tmp_path / "rob" / "summary.md"

    from unittest.mock import patch
    with patch("project.store.embeddings.get_cached_embedder", return_value=_TinyEmbedder()), \
         patch("project.store.knowledge_store.get_cached_embedder", return_value=_TinyEmbedder()):
        res = run_robustness(
            dev_queries_path=dev_q,
            dev_gold_path=None,
            out_jsonl=out_jsonl,
            out_md=out_md,
            populated_loader=_tiny_loader,
            fault_ids=("F1", "F2", "F3", "F5"),
        )

    assert out_jsonl.exists() and out_md.exists()
    recs = res["records"]
    assert len(recs) == 8
    f1 = [r for r in recs if r["fault_id"] == "F1"]
    f2 = [r for r in recs if r["fault_id"] == "F2"]
    f3 = [r for r in recs if r["fault_id"] == "F3"]
    f5 = [r for r in recs if r["fault_id"] == "F5"]
    assert all(r["abstained"] for r in f1)
    assert all(r["abstained"] for r in f2)
    assert any(r["degraded"] for r in f3)
    assert all(not r["invalid_citation_in_final"] for r in f5)
