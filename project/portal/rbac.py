"""Role-Based Access Control (RBAC) for the three fixed portal roles."""

from __future__ import annotations

from typing import Dict, FrozenSet, Optional

from project.portal.auth import Principal


class AuthorizationError(PermissionError):
    """Raised when a principal lacks the required permission."""


ROLE_PERMISSIONS: Dict[str, FrozenSet[str]] = {
    "Worker": frozenset({
        "chat:ask",
        "submission:create",
        "submission:view_own",
        "feedback:submit",
        "issue:report",
        "knowledge:view",
    }),
    "Reviewer": frozenset({
        "review:view",
        "review:claim",
        "review:approve",
        "review:reject",
        "knowledge:view",
        "issue:triage",
    }),
    "Admin": frozenset({
        "admin:dashboard",
        "admin:users",
        "admin:trace_viewer",
        "admin:monitor",
        "admin:audit",
        "admin:settings",
        "knowledge:view",
    }),
}


def has_permission(principal: Optional[Principal], permission: str) -> bool:
    """Return True iff `principal` is authenticated and holds `permission`."""
    if principal is None:
        return False
    return permission in ROLE_PERMISSIONS.get(principal.role, frozenset())


def require(principal: Optional[Principal], permission: str) -> None:
    """Enforce that `principal` holds `permission`, else raise `AuthorizationError`."""
    if principal is None:
        raise AuthorizationError("Authentication required.")
    if not has_permission(principal, permission):
        raise AuthorizationError(
            f"Role '{principal.role}' does not have permission '{permission}'."
        )
