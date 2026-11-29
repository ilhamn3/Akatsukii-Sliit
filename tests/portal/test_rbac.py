"""Tests for project.portal.rbac."""

from __future__ import annotations

import pytest

from project.portal.auth import Principal
from project.portal.rbac import AuthorizationError, has_permission, require


def test_role_permissions_and_boundaries():
    worker = Principal(user_id=1, username="w1", role="Worker")
    reviewer = Principal(user_id=2, username="r1", role="Reviewer")
    admin = Principal(user_id=3, username="a1", role="Admin")

    # Worker
    require(worker, "chat:ask")
    require(worker, "submission:create")
    with pytest.raises(AuthorizationError):
        require(worker, "review:view")
    with pytest.raises(AuthorizationError):
        require(worker, "admin:trace_viewer")

    # Reviewer
    require(reviewer, "review:view")
    require(reviewer, "review:approve")
    with pytest.raises(AuthorizationError):
        require(reviewer, "admin:trace_viewer")

    # Admin: has admin permissions, NO approval rights
    require(admin, "admin:trace_viewer")
    require(admin, "admin:users")
    assert not has_permission(admin, "review:approve")
    with pytest.raises(AuthorizationError):
        require(admin, "review:approve")
    with pytest.raises(AuthorizationError):
        require(admin, "review:claim")

    # Unauthenticated
    with pytest.raises(AuthorizationError):
        require(None, "chat:ask")
