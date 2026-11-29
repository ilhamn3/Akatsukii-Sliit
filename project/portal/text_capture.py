"""Turn a Worker's Submit Knowledge form into a text `CaptureResult` for Agent 2.

Pipeline A is unchanged: the form becomes a capture, A2 extracts a draft with a source
quote for every fact, A3 validates it and queues it for review. This module only builds
the capture (the existing `media_type="text"` path) and, for offline runs, a canned A2
response.

Each form value becomes its own transcript segment, labelled with the form field it came
from ("Symptom: ...", "Repair step 2: ..."). A real model reads the labels as context; the
canned response quotes each value exactly from its own segment, so A2's quote check
(`ground`) passes without a model call. Free-text notes are split into sentences and are
only extracted by a real model.

Segment IDs follow the A1/K7 pattern `<capture_id>-S0001`, which A3 relies on. Text
captures carry no timing, so offsets are 0.0 (as in `evaluation/extraction_metrics.py`).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from project.core.capture_schemas import CaptureResult, TranscriptSegment
from project.core.extraction_schemas import DraftFailedAttempt, ExtractedFact, ExtractedRepair, SourceQuote

ALIASES_PATH = Path(__file__).resolve().parents[1] / "data" / "entities" / "aliases.yaml"

LIST_FIELDS = ("symptoms", "steps", "tools", "parts", "safety_warnings")
SCALAR_FIELDS = ("machine_type", "machine_id", "root_cause", "outcome")
ATTEMPT_CHILDREN = ("action", "outcome", "why_failed")

LABELS = {
    "machine_type": "Machine type",
    "machine_id": "Asset",
    "symptoms": "Symptom",
    "steps": "Repair step",
    "tools": "Tool used",
    "parts": "Part replaced",
    "root_cause": "Root cause",
    "safety_warnings": "Safety precaution",
    "outcome": "Outcome",
    "action": "Tried",
    "attempt_outcome": "Result of that attempt",
    "why_failed": "Why it failed",
}

MAX_VALUE_CHARS = 500
MAX_NOTES_CHARS = 4000
MAX_ITEMS = 30


def machine_types() -> List[str]:
    """Canonical machine types from the entity catalogue (the five synthetic machines)."""
    data = yaml.safe_load(ALIASES_PATH.read_text(encoding="utf-8")) or {}
    return sorted((data.get("machines") or {}).keys())


def _clean(value: Any, name: str, *, maximum: int = MAX_VALUE_CHARS, multiline: bool = False) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    text = value.strip()
    if not text:
        return None
    allowed = "\n" if multiline else ""
    if any(ord(ch) < 32 and ch not in allowed for ch in text):
        raise ValueError(f"{name} must not contain control characters")
    if len(text) > maximum:
        raise ValueError(f"{name} must be at most {maximum} characters")
    return text


def _lines(value: Any, name: str) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = value.splitlines()
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be text or a list of lines")
    out = [v for v in (_clean(item, name) for item in value) if v]
    if len(out) > MAX_ITEMS:
        raise ValueError(f"{name} accepts at most {MAX_ITEMS} entries")
    return out


def normalize_form(form: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and normalise a submission form. Raises ValueError with a readable message.

    Accepted keys: machine_type (required), asset_id or machine_id, symptoms, steps, tools,
    parts, root_cause, failed_attempts [{action, outcome, why_failed}], safety_precautions
    or safety_warnings, outcome, notes or text (free narrative), source_trace_id (the chat
    answer that led to this submission). List fields take a list or one entry per line.
    """
    if not isinstance(form, dict):
        raise ValueError("form must be a dict")
    machine = _clean(form.get("machine_type"), "machine_type", maximum=60)
    if not machine:
        raise ValueError("Machine type is required")
    known = machine_types()
    if machine not in known:
        raise ValueError(f"Unknown machine type '{machine}'. Expected one of {known}")
    attempts = []
    for index, raw in enumerate(form.get("failed_attempts") or []):
        if not isinstance(raw, dict):
            raise ValueError("failed_attempts entries must be dicts")
        entry = {child: _clean(raw.get(child), f"failed_attempts.{index}.{child}") for child in ATTEMPT_CHILDREN}
        if entry["action"]:
            attempts.append(entry)
        elif entry["outcome"] or entry["why_failed"]:
            raise ValueError(f"Failed attempt {index + 1} needs the action that was tried")
    clean = {
        "machine_type": machine,
        "machine_id": _clean(form.get("asset_id", form.get("machine_id")), "asset_id", maximum=60),
        "symptoms": _lines(form.get("symptoms"), "symptoms"),
        "steps": _lines(form.get("steps"), "steps"),
        "tools": _lines(form.get("tools"), "tools"),
        "parts": _lines(form.get("parts"), "parts"),
        "root_cause": _clean(form.get("root_cause"), "root_cause"),
        "failed_attempts": attempts[:MAX_ITEMS],
        "safety_warnings": _lines(form.get("safety_precautions", form.get("safety_warnings")), "safety_precautions"),
        "outcome": _clean(form.get("outcome"), "outcome"),
        "notes": _clean(form.get("notes", form.get("text")), "notes", maximum=MAX_NOTES_CHARS, multiline=True),
        "source_trace_id": _clean(form.get("source_trace_id"), "source_trace_id", maximum=80),
    }
    if not (clean["symptoms"] or clean["steps"] or clean["root_cause"] or clean["notes"]):
        raise ValueError("Describe the problem: give symptoms, repair steps, a root cause or notes")
    return clean


def _plan(clean: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """(fact path, value, segment text) in reading order. Notes use path 'notes'."""
    plan: List[Tuple[str, str, str]] = []
    for name in ("machine_type", "machine_id"):
        if clean[name]:
            plan.append((name, clean[name], f"{LABELS[name]}: {clean[name]}"))
    for value in clean["symptoms"]:
        plan.append(("symptoms", value, f"{LABELS['symptoms']}: {value}"))
    if clean["root_cause"]:
        plan.append(("root_cause", clean["root_cause"], f"{LABELS['root_cause']}: {clean['root_cause']}"))
    for number, value in enumerate(clean["steps"], start=1):
        plan.append(("steps", value, f"{LABELS['steps']} {number}: {value}"))
    for name in ("tools", "parts", "safety_warnings"):
        for value in clean[name]:
            plan.append((name, value, f"{LABELS[name]}: {value}"))
    for index, attempt in enumerate(clean["failed_attempts"]):
        for child, label in (("action", "action"), ("outcome", "attempt_outcome"), ("why_failed", "why_failed")):
            if attempt[child]:
                plan.append((f"failed_attempts.{index}.{child}", attempt[child], f"{LABELS[label]}: {attempt[child]}"))
    if clean["outcome"]:
        plan.append(("outcome", clean["outcome"], f"{LABELS['outcome']}: {clean['outcome']}"))
    if clean["notes"]:
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", clean["notes"]):
            if sentence.strip():
                plan.append(("notes", sentence.strip(), f"Note: {sentence.strip()}"))
    return plan


def source_hash(clean: Dict[str, Any], *, submitter_id: Optional[int] = None) -> str:
    """SHA-256 of the normalised form and its submitter (the submission is the source)."""
    payload = {"submitter_id": submitter_id, "form": {k: v for k, v in clean.items() if k != "source_trace_id"}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def text_to_capture(form: Dict[str, Any], *, submitter_id: Optional[int] = None) -> CaptureResult:
    """Build the text `CaptureResult` for a submission form (normalising it first)."""
    clean = normalize_form(form)
    digest = source_hash(clean, submitter_id=submitter_id)
    capture_id = f"CAP-PTL-{digest[:20].upper()}"
    plan = _plan(clean)
    segments = [TranscriptSegment(evidence_id=f"{capture_id}-S{i:04d}", start_seconds=0.0, end_seconds=0.0,
                                  text=text) for i, (_, _, text) in enumerate(plan, start=1)]
    return CaptureResult(
        capture_id=capture_id, source_path=f"portal-submission:{capture_id}", source_sha256=digest,
        media_type="text", language="en", text="\n".join(s.text for s in segments),
        segments=segments, review_required=False,
    )


def canned_extraction(form: Dict[str, Any], capture: CaptureResult) -> ExtractedRepair:
    """Offline A2 response: each structured form value, quoted from its own segment.

    Used with `FakeLLM` in tests and when FACTORY_FAKE_LLM=1. A2 still runs its quote
    check and marks the draft `offline_fixture_output`, which the Review Queue shows.
    Free-text notes are not extracted (no model).
    """
    clean = normalize_form(form)
    plan = _plan(clean)
    if len(plan) != len(capture.segments):
        raise ValueError("Capture does not belong to this form")

    def fact(index: int) -> ExtractedFact:
        _, value, _ = plan[index]
        return ExtractedFact(value=value, sources=[SourceQuote(segment_id=capture.segments[index].evidence_id,
                                                               quote=value)])

    scalars: Dict[str, Optional[ExtractedFact]] = {name: None for name in SCALAR_FIELDS}
    lists: Dict[str, List[ExtractedFact]] = {name: [] for name in LIST_FIELDS}
    attempts: Dict[int, Dict[str, Optional[ExtractedFact]]] = {}
    for index, (path, _, _) in enumerate(plan):
        if path in scalars:
            scalars[path] = fact(index)
        elif path in lists:
            lists[path].append(fact(index))
        elif path.startswith("failed_attempts."):
            _, number, child = path.split(".")
            attempts.setdefault(int(number), {c: None for c in ATTEMPT_CHILDREN})[child] = fact(index)
    return ExtractedRepair(
        **scalars, **lists,
        failed_attempts=[DraftFailedAttempt(**attempts[k]) for k in sorted(attempts)],
    )
