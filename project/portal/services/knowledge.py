"""Knowledge search and record detail over the verified KnowledgeStore (read-only).

Used by the Worker's Knowledge Search page and the Reviewer's Approved Knowledge page. Pages call
these functions; they never import the store themselves.

Every record carries a provenance badge, so seeded data is never mistaken for reviewed data:

* ``seeded synthetic``: the 400 seeded episodes (``verified_by`` starts with ``synthetic``, for
  example ``synthetic-generator (not human-reviewed)``). Nobody reviewed them one by one.
* ``reviewer-approved``: written by the Review Queue on approval; ``verified_by`` is the reviewer.

The store is only read. Nothing here changes retrieval, and no portal data is written to the
store. Filters run in memory; the store holds a few hundred records.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from project.portal.auth import Principal
from project.portal.rbac import require

SEEDED = "seeded synthetic"
APPROVED = "reviewer-approved"


def _trace() -> str:
    return f"TR-PORTAL-KNOWLEDGE-{uuid.uuid4().hex[:8].upper()}"


_STORE = None


def _default_store():
    """Same store the chat answers from (FACTORY_MEMORY_STORAGE), so search and answers agree.

    Opened once per process and reused: KnowledgeStore re-reads committed records on every query
    (revision-keyed projection), so newly approved records still appear without a restart.
    """
    global _STORE
    if _STORE is None:
        from project.store.knowledge_store import KnowledgeStore
        _STORE = KnowledgeStore()
    return _STORE


def provenance_badge(verified_by: str) -> Dict[str, Optional[str]]:
    """Badge for a record: seeded synthetic, or reviewer-approved with the reviewer's name."""
    who = (verified_by or "").strip()
    if not who or who.casefold().startswith("synthetic"):
        return {"badge": SEEDED, "reviewer": None, "verified_by": who}
    return {"badge": APPROVED, "reviewer": who, "verified_by": who}


def _as_dt(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.utcoffset() is not None else dt.replace(tzinfo=timezone.utc)


def _summary(episode, score: Optional[float] = None) -> Dict[str, Any]:
    r = episode.record
    return {
        "episode_id": episode.episode_id,
        "machine_type": r.machine_type,
        "machine_id": r.machine_id,
        "symptoms": list(r.symptoms),
        "root_cause": r.root_cause,
        "steps": [s.description for s in r.steps],
        "safety_warnings": list(r.safety_warnings),
        "verified_at": episode.verified_at.isoformat(),
        "similarity": score,
        **provenance_badge(episode.verified_by),
    }


def _matches(episode, *, machine, asset, verified_after, verified_before, text, badge) -> bool:
    r = episode.record
    if machine and " ".join(r.machine_type.split()).casefold() != " ".join(machine.split()).casefold():
        return False
    if asset and (r.machine_id or "").strip().casefold() != asset.strip().casefold():
        return False
    if verified_after and episode.verified_at < verified_after:
        return False
    if verified_before and episode.verified_at > verified_before:
        return False
    if text:
        needle = text.strip().casefold()
        haystack = " ".join([r.root_cause, *(s.description for s in r.steps)]).casefold()
        if needle not in haystack:
            return False
    if badge and provenance_badge(episode.verified_by)["badge"] != badge:
        return False
    return True


def search(
    principal: Optional[Principal],
    query: Optional[str] = None,
    *,
    machine: Optional[str] = None,
    asset: Optional[str] = None,
    verified_after: Any = None,
    verified_before: Any = None,
    text: Optional[str] = None,
    badge: Optional[str] = None,
    limit: int = 20,
    store=None,
) -> List[Dict[str, Any]]:
    """Search verified records.

    With a ``query``, records are ranked by symptom similarity (``search_symptoms``; the score is
    similarity, not confidence). Without one, all records are listed, newest first. Filters:
    machine type, asset ID, verification date range, a phrase in the root cause or fix steps, and
    the provenance badge. There is no category filter; the data has no categories.
    """
    require(principal, "knowledge:view")
    if badge is not None and badge not in (SEEDED, APPROVED):
        raise ValueError(f"Invalid badge '{badge}'. Expected '{SEEDED}' or '{APPROVED}'.")
    if limit < 1:
        raise ValueError("limit must be positive")
    store = store or _default_store()
    trace = _trace()
    filters = dict(machine=machine, asset=asset, verified_after=_as_dt(verified_after),
                   verified_before=_as_dt(verified_before), text=text, badge=badge)
    episodes, _ = store.snapshot(trace_id=trace, operation="PORTAL_KNOWLEDGE_SEARCH")
    by_id = {e.episode_id: e for e in episodes}
    if query and query.strip():
        ranked = store.search_symptoms(query, trace_id=trace, k=max(len(episodes), 1), machine_type=machine)
        hits = [(by_id[ev.episode_id], ev.similarity_score) for ev in ranked if ev.episode_id in by_id]
    else:
        hits = [(e, None) for e in sorted(episodes, key=lambda e: e.verified_at, reverse=True)]
    out = [_summary(e, s) for e, s in hits if _matches(e, **filters)]
    return out[:limit]


def by_machine(principal: Optional[Principal], machine: str, *, store=None) -> List[Dict[str, Any]]:
    """All verified records for one machine type, newest first."""
    require(principal, "knowledge:view")
    if not (machine or "").strip():
        raise ValueError("machine is required")
    store = store or _default_store()
    episodes = store.by_machine(machine, trace_id=_trace())
    return [_summary(e) for e in sorted(episodes, key=lambda e: e.verified_at, reverse=True)]


def record_detail(principal: Optional[Principal], episode_id: str, *, store=None) -> Optional[Dict[str, Any]]:
    """Full record with provenance for the record page, or None if it doesn't exist.

    Includes the badge, the capture source, evidence spans, which fields a reviewer supplied or
    corrected, and entity links. The queue's review trail comes from the review service.
    """
    require(principal, "knowledge:view")
    store = store or _default_store()
    episode = store.get(episode_id, trace_id=_trace())
    if episode is None:
        return None
    r, p = episode.record, episode.provenance
    return {
        **_summary(episode),
        "tools": list(r.tools),
        "parts": list(r.parts),
        "failed_attempts": [fa.model_dump(mode="json") for fa in r.failed_attempts],
        "evidence_id": r.evidence_id,
        "source": r.source,
        "outcome": episode.outcome,
        "provenance": {
            "capture_id": p.capture_id,
            "source_type": p.source_type,
            "source_sha256": p.source_sha256,
            "extraction_model": p.extraction_model,
            "prompt_version": p.prompt_version,
            "reviewer_supplied_fields": list(p.reviewer_supplied_fields),
            "evidence_spans": [s.model_dump(mode="json") for s in p.evidence_spans],
            "entity_links": [l.model_dump(mode="json") for l in p.entity_links],
        },
    }
