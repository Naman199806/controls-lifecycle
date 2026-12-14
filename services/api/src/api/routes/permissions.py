"""Who can do what (brief 206): the permission matrix, session timeout and the links that need no login.

GET    /settings/permissions                 the matrix (roles x actions), the plant's overrides and what YOU may do
PUT    /settings/permissions                 admin: set the plant's overrides (tighten only; the safety floor holds)
GET    /plants/{plant_id}/security           session timeout minutes for the plant (default 480)
PUT    /plants/{plant_id}/security           admin: change it (15 to 1440)
GET    /settings/links                       admin: every shift-board and guest link: who made it, when, expires, last opened
POST   /settings/links                       admin: make one with the default expiry (board 30 days, guest 7)
DELETE /settings/links/{link_id}             admin: revoke now

Every change writes an audit row (who, when, before/after summary, IP and device type). Fixed rules, no AI. Read-only
toward PLCs, MES and CMMS. The router is not registered in api.main by this brief's author; see the PR's integration notes.
"""
from __future__ import annotations

import logging
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from store import audit, permissions as matrix, routing

from ..core.audit_context import client_detail, note_change
from ..core.permissions import require_permission
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["permissions"])
log = logging.getLogger("api.permissions")


# ---- schemas ----------------------------------------------------------------------------------------------------

class OverrideIn(BaseModel):
    action: str = Field(max_length=80)
    role: str = Field(max_length=40)
    team_id: Optional[UUID] = None


class OverridesIn(BaseModel):
    overrides: list[OverrideIn] = Field(max_length=matrix.MAX_OVERRIDES)


class SecurityIn(BaseModel):
    session_timeout_minutes: int = Field(ge=matrix.SESSION_MIN, le=matrix.SESSION_MAX)


class LinkIn(BaseModel):
    plant_id: UUID
    kind: Literal["board", "guest"]
    ticket_id: Optional[UUID] = None
    label: str = Field(default="", max_length=60)
    days: Optional[int] = Field(default=None, ge=1, le=matrix.BOARD_MAX_DAYS)
    your_name: str = Field(min_length=1, max_length=120)


# ---- helpers ----------------------------------------------------------------------------------------------------

def _summary(overrides: list[matrix.Override]) -> dict[str, Any]:
    return {"denied": len(overrides),
            "rules": [f"{o.action}:{o.role}" + (f"@team:{str(o.team_id)[:8]}" if o.team_id else "") for o in overrides][:20]}


def _audit(s: Any, request: Request, action: str, *, target_table: str, target_id: Optional[str] = None,
           before: Optional[dict[str, Any]] = None, after: Optional[dict[str, Any]] = None, **extra: Any) -> None:
    """An explicit, same-transaction audit row with who/what/before-after/IP/device: it exists only if the change did."""
    from ..core.audit_context import clean_summary
    detail = {**client_detail(request.scope), **clean_summary(extra)}
    if before is not None:
        detail["before"] = clean_summary(before)
    if after is not None:
        detail["after"] = clean_summary(after)
    audit.record(s, action, source="app", target_table=target_table, target_id=target_id, detail=detail)


def _link_out(r: dict[str, Any]) -> dict[str, Any]:
    keep = ("id", "plant_id", "plant_name", "kind", "ticket_id", "ticket_number", "ticket_title", "label", "created_by",
            "created_by_name", "created_at", "expires_at", "revoked_at", "last_opened_at", "open_count", "status")
    return {k: (str(r[k]) if isinstance(r.get(k), UUID) else r.get(k)) for k in keep}


# ---- matrix -----------------------------------------------------------------------------------------------------

@router.get("/settings/permissions")
def get_permissions(principal=Depends(require("plant:read"))) -> dict[str, Any]:
    with tenant_db(principal) as s:
        ctx = matrix.context(s)
        ov = matrix.overrides(s)
        teams = [{"id": str(r.id), "name": r.name} for r in s.conn.execute(
            text("select id, name from team order by name limit 100"))]
        mine = sorted(a for a in matrix.ACTIONS if matrix.is_allowed(
            a, role=ctx.role, team_ids=ctx.team_ids, tenant_admin=ctx.tenant_admin, overrides=ov))
    return {
        "roles": [{"id": r, "label": matrix.ROLE_LABEL[r]} for r in matrix.ROLES],
        "domains": [{"id": d, "label": matrix.DOMAIN_LABEL[d]} for d in matrix.DOMAINS],
        "matrix": matrix.matrix_view(ov),
        "admin_only": list(matrix.ADMIN_ONLY),
        "teams": teams,
        "me": {"role": ctx.role, "tenant_admin": ctx.tenant_admin, "allowed": mine},
        "rules": ["Defaults are fixed. An admin can take a permission away from a role (or from one team's members); nobody can add one.",
                  "Safety floor: the roles a controlled line-book change always needs cannot be removed.",
                  "Owners and admins can always do everything, so tightening never locks the plant out."],
    }


@router.put("/settings/permissions")
def put_permissions(body: OverridesIn, request: Request,
                    principal=Depends(require_permission("permissions.edit"))) -> dict[str, Any]:
    new = [matrix.Override(o.action, o.role, o.team_id) for o in body.overrides]
    with tenant_db(principal) as s:
        before = matrix.overrides(s)
        stored = matrix.replace_overrides(s, new)
        _audit(s, request, "permissions.changed", target_table="permission_override",
               before=_summary(before), after=_summary(stored))
    note_change(request, before=_summary(before), after=_summary(stored))
    return {"matrix": matrix.matrix_view(stored), "overrides": [
        {"action": o.action, "role": o.role, "team_id": str(o.team_id) if o.team_id else None} for o in stored]}


# ---- session timeout --------------------------------------------------------------------------------------------

@router.get("/plants/{plant_id}/security")
def get_security(plant_id: UUID, principal=Depends(require("plant:read"))) -> dict[str, Any]:
    with tenant_db(principal) as s:
        sec = matrix.get_security(s, plant_id)
    return {**sec, "plant_id": str(plant_id), "min": matrix.SESSION_MIN, "max": matrix.SESSION_MAX}


@router.put("/plants/{plant_id}/security")
def put_security(plant_id: UUID, body: SecurityIn, request: Request,
                 principal=Depends(require_permission("permissions.edit"))) -> dict[str, Any]:
    with tenant_db(principal) as s:
        before = matrix.get_security(s, plant_id)
        sec = matrix.set_security(s, plant_id, session_timeout_minutes=body.session_timeout_minutes)
        _audit(s, request, "plant_security.changed", target_table="plant_security", target_id=str(plant_id),
               before={"session_timeout_minutes": before["session_timeout_minutes"]},
               after={"session_timeout_minutes": sec["session_timeout_minutes"]})
    return {**sec, "plant_id": str(plant_id), "min": matrix.SESSION_MIN, "max": matrix.SESSION_MAX}


# ---- links that need no login -----------------------------------------------------------------------------------

@router.get("/settings/links")
def list_links(include_inactive: bool = Query(default=False), principal=Depends(require("plant:read"))) -> dict[str, Any]:
    with tenant_db(principal) as s:
        items = matrix.list_links(s, include_inactive=include_inactive)
    return {"items": [_link_out(i) for i in items],
            "defaults": {"board_days": matrix.BOARD_DAYS, "guest_days": matrix.GUEST_DAYS}}


@router.post("/settings/links", status_code=201)
def make_link(body: LinkIn, request: Request,
              principal=Depends(require_permission("links.manage"))) -> dict[str, Any]:
    days = matrix.link_days(body.kind, body.days)
    with tenant_db(principal) as s:
        made = routing.create_link(s, body.plant_id, kind=body.kind, by=(UUID(str(principal.user_id)), body.your_name.strip()),
                                   label=body.label, ticket_id=body.ticket_id, days=days)
        expires = made["expires_at"] or matrix.apply_default_expiry(s, made["id"], body.kind, days)
        _audit(s, request, "link.created", target_table="access_link", target_id=str(made["id"]),
               after={"kind": body.kind, "days": days, "ticket_id": str(body.ticket_id) if body.ticket_id else None})
    path = f"/tickets/{'board' if body.kind == 'board' else 'guest'}/{made['token']}"
    return {"id": str(made["id"]), "kind": body.kind, "expires_at": expires, "token": made["token"], "path": path}


@router.delete("/settings/links/{link_id}", status_code=204)
def revoke_link(link_id: UUID, request: Request, principal=Depends(require_permission("links.manage"))) -> None:
    with tenant_db(principal) as s:
        gone = matrix.revoke_link(s, link_id)
        _audit(s, request, "link.revoked", target_table="access_link", target_id=str(link_id),
               before={"status": "active"}, after={"status": "revoked", "kind": gone["kind"], "label": gone["label"]})
