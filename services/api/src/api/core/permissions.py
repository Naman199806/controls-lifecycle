"""The shared permission dependency (brief 206): one check for every write route, not a copy per route.

    @router.post("/tickets/{id}/close")
    def close(id: UUID, principal=Depends(require_permission("tickets.close"))): ...

``require_permission(action)`` first runs the scope check (``plant:write`` by default, the same ``require`` every route
uses), then asks the matrix (``store.permissions``) whether this caller's role may do ``action``. Tenant owners and
admins pass. Service principals (API keys, the collector) are decided by their scopes alone: the matrix is about people.
A refusal is a 403 that names what the role cannot do, and the audit row of the request says which permission refused it.

The matrix lookup is a FastAPI dependency (``get_permission_resolver``), so tests swap it with
``app.dependency_overrides`` and never need a database. ``tests/test_write_route_permissions.py`` lists every write route
and fails when one has no check and is not on the reviewed list.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Protocol

from fastapi import Depends, HTTPException, Request
from store import permissions as matrix

from .auth import DEV_USER_ID, Principal, require
from .audit_context import note_change
from .settings import get_settings

log = logging.getLogger("api.permissions")

#: Attribute set on every dependency this module makes: the action it enforces (the coverage test reads it).
ACTION_ATTR = "permission_action"


class PermissionResolver(Protocol):
    def allowed(self, principal: Principal, action: str) -> bool: ...


class DbPermissionResolver:
    """Production resolver: the caller's role, teams and the plant's overrides from the database, under RLS."""

    def allowed(self, principal: Principal, action: str) -> bool:
        if principal.kind == "service":
            return True                                  # scopes already decided it
        if principal.user_id == DEV_USER_ID and get_settings().APP_ENV == "dev":
            return True                                  # local dev principal acts as an admin
        from ..db import check_owner, tenant_db
        with tenant_db(check_owner(principal)) as s:
            return matrix.check(s, action)


def get_permission_resolver() -> PermissionResolver:
    return DbPermissionResolver()


def forbidden(action: str) -> HTTPException:
    spec = matrix.ACTIONS.get(action)
    label = spec.label if spec else matrix.ADMIN_ONLY_LABEL.get(action, "Do this")
    what = label[0].lower() + label[1:]
    admin_only = action in matrix.ADMIN_ONLY
    who = "Only a plant admin can do this." if admin_only else "Ask a plant admin if you need it."
    return HTTPException(403, f"Your role is not allowed to {what}. {who}")


def require_permission(action: str, scope: str | None = "plant:write") -> Callable[..., Any]:
    """Route dependency: scope check, then the matrix. Raises ValueError at import time for an unknown action."""
    if action not in matrix.ACTIONS and action not in matrix.ADMIN_ONLY:
        raise ValueError(f"unknown permission action: {action}")
    auth = require(scope)

    def dependency(request: Request, principal: Principal = Depends(auth),
                   resolver: PermissionResolver = Depends(get_permission_resolver)) -> Principal:
        if not resolver.allowed(principal, action):
            log.info("permission refused", extra={"permission": action, "tenant_id_checked": principal.tenant_id})
            note_change(request, permission=action, refused=True)
            raise forbidden(action)
        return principal

    setattr(dependency, ACTION_ATTR, action)
    return dependency


def require_company_admin() -> Callable[..., Any]:
    """Brief 392: a company's own API keys, webhooks, integrations and partner connections belong to its owners and
    admins (``company.settings``), reads as well as writes. Racklore staff and operator keys (the ``admin`` scope) pass
    as before; no other key does."""
    auth = require(None)

    def dependency(request: Request, principal: Principal = Depends(auth),
                   resolver: PermissionResolver = Depends(get_permission_resolver)) -> Principal:
        if is_staff(principal):
            return principal
        scope = "plant:read" if request.method == "GET" else "plant:write"
        if principal.kind != "user" or not principal.has_scope(scope):
            raise HTTPException(403, "Not allowed to perform this action")
        if not resolver.allowed(principal, "company.settings"):
            log.info("permission refused", extra={"permission": "company.settings", "tenant_id_checked": principal.tenant_id})
            note_change(request, permission="company.settings", refused=True)
            raise forbidden("company.settings")
        return principal

    setattr(dependency, ACTION_ATTR, "company.settings")
    return dependency


def is_staff(principal: Principal) -> bool:
    """Racklore staff and operator keys: the ``admin`` scope, which no company role gets."""
    return principal.has_scope("admin")


def staff_only(principal: Principal, what: str) -> None:
    """For the parts of a company route that stay Racklore's (a secret held by our host is not the company's to name)."""
    if not is_staff(principal):
        raise HTTPException(403, f"Only Racklore staff can {what}")


def permission_actions(dependant: Any) -> set[str]:
    """Every permission action found in a route's dependency tree (used by the coverage test)."""
    found: set[str] = set()
    for dep in getattr(dependant, "dependencies", []):
        action = getattr(dep.call, ACTION_ATTR, None)
        if action:
            found.add(action)
        found |= permission_actions(dep)
    return found


__all__ = ["ACTION_ATTR", "DbPermissionResolver", "PermissionResolver", "forbidden", "get_permission_resolver",
           "permission_actions", "require_permission",
           "require_company_admin", "is_staff", "staff_only"]
