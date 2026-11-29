"""Read-only trace monitoring service for Admin Agent & Safety Monitor."""

from __future__ import annotations

from collections import defaultdict
import math
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple

from project.core.trace import DEFAULT_LOG_PATH, read_trace
from project.portal.auth import Principal
from project.portal.rbac import require

_CACHE_TTL_S = 30.0
_STATS_CACHE: Dict[Tuple[str, int, Any], Tuple[float, Dict[str, Any]]] = {}

_NON_UI_TRACE_PREFIXES = (
    "TR-TEST",
    "TR-DEV",
    "TR-EVAL",
    "TR-BENCH",
    "TR-PROP",
    "TR-REF",
    "TR-ERR",
    "TR-ROB",
)


def clear_monitoring_cache() -> None:
    """Clear the in-memory monitoring cache."""
    _STATS_CACHE.clear()


def is_fake_or_stub_event(ev: Dict[str, Any]) -> bool:
    """Return True if a trace event came from FakeLLM or a stub node."""
    if bool(ev.get("stub")):
        return True
    llm = str(ev.get("llm") or "").strip().lower()
    if llm in {"fake", "fakellm", "stub"} or "fake" in llm:
        return True
    return False


def is_test_or_eval_event(ev: Dict[str, Any]) -> bool:
    """Return True if a trace event belongs to a test, evaluation, or benchmark run."""
    tid = str(ev.get("trace_id") or "").upper()
    if any(tid.startswith(pref) for pref in _NON_UI_TRACE_PREFIXES):
        return True
    sid = str(ev.get("session_id") or "").strip().lower()
    if sid and any(tok in sid for tok in ("test", "eval", "bench", "rob", "prop")):
        return True
    return False


def _truthy(value: Any) -> bool:
    """Trace digests store scalars as strings ("True", "False", "0.4"); read them back safely."""
    if isinstance(value, str):
        return value.strip().lower() not in {"", "false", "none", "null", "0", "[]", "{}"}
    return bool(value)


def _output(ev: Dict[str, Any]) -> Dict[str, Any]:
    """The event's output: TraceLogger writes `output_digest`; older/injected rows may use `output_data`."""
    for key in ("output_digest", "output_data"):
        value = ev.get(key)
        if isinstance(value, dict):
            return value
    return {}


def portal_trace_ids(conn) -> set:
    """Trace IDs of runs the portal started: Worker chats (`chat_log`) are the UI runs.

    Pipeline B trace IDs are random (`TR-xxxxxxxx`) for UI, dev-eval and benchmark runs alike,
    so a prefix cannot tell them apart; the chat log can.
    """
    try:
        return {str(r[0]) for r in conn.execute("SELECT DISTINCT trace_id FROM chat_log")}
    except Exception:
        return set()


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    rank = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(sorted_vals[lo])
    frac = rank - lo
    return float(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]))


def _compute_stats(events: List[Dict[str, Any]], ui_trace_ids: Optional[set] = None) -> Dict[str, Any]:
    by_trace: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for ev in events:
        tid = str(ev.get("trace_id") or "").strip()
        if tid:
            by_trace[tid].append(ev)

    real_traces: Dict[str, List[Dict[str, Any]]] = {}
    for tid, evs in by_trace.items():
        if ui_trace_ids is not None and tid not in ui_trace_ids:
            continue
        if any(is_fake_or_stub_event(e) or is_test_or_eval_event(e) for e in evs):
            continue
        real_traces[tid] = evs

    total_runs = len(real_traces)
    if total_runs == 0:
        return {
            "has_data": False,
            "status_message": "no real runs yet",
            "total_runs": 0,
            "total_events": 0,
            "abstained_count": 0,
            "abstain_rate": 0.0,
            "escalated_count": 0,
            "escalate_rate": 0.0,
            "vetoed_count": 0,
            "veto_rate": 0.0,
            "degraded_count": 0,
            "latency_p50_ms": 0.0,
            "latency_p95_ms": 0.0,
            "latency_max_ms": 0.0,
        }

    abstained_count = 0
    escalated_count = 0
    vetoed_count = 0
    degraded_count = 0
    latencies: List[float] = []
    total_events = 0

    for evs in real_traces.values():
        total_events += len(evs)
        decisions = {str(e.get("decision") or "").upper() for e in evs}
        out_blobs = [_output(e) for e in evs]

        is_abstain = "ABSTAIN" in decisions or any(_truthy(o.get("abstained")) for o in out_blobs)
        is_escalate = any("ESCALAT" in d for d in decisions) or any(
            _truthy(o.get("escalated")) or _truthy(o.get("escalation_ticket_id")) for o in out_blobs
        )
        is_veto = any("VETO" in d or "REFUS" in d for d in decisions)
        is_degraded = any(_truthy(e.get("degraded")) for e in evs) or any(
            str(o.get("llm_check") or "").startswith(("skipped", "unavailable")) for o in out_blobs
        )

        if is_abstain:
            abstained_count += 1
        if is_escalate:
            escalated_count += 1
        if is_veto:
            vetoed_count += 1
        if is_degraded:
            degraded_count += 1

        trace_lat = sum(float(e["latency_ms"]) for e in evs if isinstance(e.get("latency_ms"), (int, float)))
        if trace_lat > 0:
            latencies.append(trace_lat)

    latencies.sort()
    return {
        "has_data": True,
        "status_message": "ok",
        "total_runs": total_runs,
        "total_events": total_events,
        "abstained_count": abstained_count,
        "abstain_rate": abstained_count / total_runs,
        "escalated_count": escalated_count,
        "escalate_rate": escalated_count / total_runs,
        "vetoed_count": vetoed_count,
        "veto_rate": vetoed_count / total_runs,
        "degraded_count": degraded_count,
        "latency_p50_ms": _percentile(latencies, 50),
        "latency_p95_ms": _percentile(latencies, 95),
        "latency_max_ms": float(latencies[-1]) if latencies else 0.0,
    }


def get_monitoring_stats(
    principal: Optional[Principal],
    *,
    log_path: Optional[Path | str] = None,
    ui_trace_ids: Optional[set] = None,
) -> Dict[str, Any]:
    """Cached trace statistics. With `ui_trace_ids` (see `portal_trace_ids`), only those runs count."""
    require(principal, "admin:monitor")
    target = Path(log_path) if log_path is not None else Path(DEFAULT_LOG_PATH)
    mtime_ns = target.stat().st_mtime_ns if target.exists() else 0
    ids_key = hash(frozenset(ui_trace_ids)) if ui_trace_ids is not None else None
    cache_key = (str(target), mtime_ns, ids_key)
    now = time.monotonic()
    cached = _STATS_CACHE.get(cache_key)
    if cached is not None and (now - cached[0]) < _CACHE_TTL_S:
        return dict(cached[1])

    events = read_trace(str(target))
    stats = _compute_stats(events, ui_trace_ids)
    _STATS_CACHE[cache_key] = (now, stats)
    return dict(stats)
