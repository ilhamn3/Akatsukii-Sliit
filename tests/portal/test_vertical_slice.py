"""Vertical-slice integration test (written first as a failing test per section 1).

Path:
  Worker submits repair text -> A2 extraction & A3 validation -> Review Queue ->
  Reviewer claims, corrects & approves -> Worker asks a question and answer cites
  the new record -> Admin opens that run in the Trace Viewer.
"""

from __future__ import annotations

from pathlib import Path
import pytest


@pytest.mark.xfail(reason="needs Kavibarath services", strict=True)
def test_vertical_slice_end_to_end(tmp_path: Path):
    from project.portal.auth import create_user, login
    from project.portal.db import ensure_schema, get_portal_db
    from project.portal.services import review, submissions  # noqa: F401

    conn = get_portal_db(storage_root=tmp_path / "portal-demo")
    ensure_schema(conn)
    create_user(conn, "worker1", "pw-1", "Worker")
    create_user(conn, "reviewer1", "pw-2", "Reviewer")
    worker = login(conn, "worker1", "pw-1")
    reviewer = login(conn, "reviewer1", "pw-2")

    sub = submissions.submit(worker, {"machine_type": "cnc_lathe", "text": "Cleaned chiller filter."})
    review.claim(reviewer, sub["queue_item_id"])
    review.approve_with_corrections(reviewer, sub["queue_item_id"], {})
    assert submissions.status_of(sub["id"]) == "approved"
