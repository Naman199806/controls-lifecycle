"""SCIM-style deprovisioning (brief 276): the identity provider tells us a person is gone.

SCIM 2.0 subset (RFC 7644) that Microsoft Entra ID and Okta call for the lifecycle step that matters to security:

GET    /scim/v2/ServiceProviderConfig     what we support (no bulk, no password change, PATCH yes)
GET    /scim/v2/Users?filter=userName eq "a@b.c"   find a person (the IdP checks before it changes anything)
GET    /scim/v2/Users/{id}                one person and whether they are active
PATCH  /scim/v2/Users/{id}                ``active: false`` revokes, ``active: true`` restores; ``roles`` sets the job
DELETE /scim/v2/Users/{id}                revokes (the person's work history keeps its author)

Creating people is not offered here: people join through an invite or first SSO sign-in, so a SCIM push cannot
silently hand out access. A revoked person is refused by the API within minutes (core/deprovision.py).

Credential: a company API key (Settings > API keys) used as the SCIM bearer token; it must be a service key with
``plant:write``. A person's own session cannot call this. Read-only toward plant systems; this touches our own
membership data only.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

from ..core import deprovision
from ..db import get_engine
from ..deps import require

log = logging.getLogger("api.scim")
router = APIRouter(prefix="/scim/v2", tags=["scim"])

USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
_FILTER = re.compile(r'^\s*userName\s+eq\s+"([^"\\]{1,254})"\s*$', re.I)


class PatchOperation(BaseModel):
    op: str
    path: Optional[str] = None
    value: Any = None


class PatchBody(BaseModel):
    schemas: list[str] = [PATCH_SCHEMA]
    Operations: list[PatchOperation]


def _service(principal: Any) -> Any:
    if principal.kind != "service":
        raise _err(403, "SCIM needs a company API key, not a person's session")
    return principal


def _err(status: int, detail: str) -> HTTPException:
    return HTTPException(status, detail)


def _user_id(raw: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError:
        raise _err(404, "No such user") from None


def _out(u: Any) -> dict:
    return {"schemas": [USER_SCHEMA], "id": str(u.user_id), "userName": u.email or str(u.user_id), "active": u.active,
            "emails": [{"value": u.email, "primary": True}] if u.email else [], "meta": {"resourceType": "User"}}


def _session():
    import store

    return store.service_session(get_engine())


@router.get("/ServiceProviderConfig")
def service_provider_config(principal=Depends(require("plant:write"))) -> dict:
    _service(principal)
    return {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
            "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
            "filter": {"supported": True, "maxResults": 5}, "changePassword": {"supported": False},
            "sort": {"supported": False}, "etag": {"supported": False},
            "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Company API key",
                                       "description": "Use a company API key with plant:write as the bearer token"}]}


@router.get("/Users")
def list_users(filter: str = Query(default="", max_length=300), principal=Depends(require("plant:write"))) -> dict:
    from store import scim

    _service(principal)
    m = _FILTER.match(filter)
    if not m:
        raise _err(400, 'Only the filter userName eq "<email>" is supported')
    with _session() as s:
        found = scim.find_by_email(s, principal.tenant_id, m.group(1))
    return {"schemas": [LIST_SCHEMA], "totalResults": len(found), "startIndex": 1, "itemsPerPage": len(found),
            "Resources": [_out(u) for u in found]}


@router.get("/Users/{user_id}")
def get_user(user_id: str, principal=Depends(require("plant:write"))) -> dict:
    from store import scim

    _service(principal)
    with _session() as s:
        u = scim.get(s, principal.tenant_id, _user_id(user_id))
    if u is None:
        raise _err(404, "No such user")
    return _out(u)


def _apply(principal: Any, uid: UUID, active: bool) -> dict:
    from store import scim
    from store.errors import StoreInvalidTransition

    with _session() as s:
        try:
            done = scim.deactivate(s, principal.tenant_id, uid) if not active else scim.reactivate(
                s, principal.tenant_id, uid)
        except StoreInvalidTransition as e:
            raise _err(409, e.message if hasattr(e, "message") else str(e)) from None
        if not done:
            raise _err(404, "No such user")
        u = scim.get(s, principal.tenant_id, uid)
    deprovision.forget(str(principal.tenant_id), str(uid))
    log.info("scim active changed", extra={"active": active})
    return _out(u)


_KEEP = object()


def _role_names(v: Any) -> list[str]:
    items = v if isinstance(v, list) else [v]
    return [x for x in (i.get("value") if isinstance(i, dict) else i for i in items) if isinstance(x, str)]


def _wants_job(body: PatchBody) -> Any:
    """The job a PATCH's ``roles`` asks for (brief 335): a job name, None to take it away, or _KEEP when roles are not
    part of the request. The names are those of ``store.permissions.map_idp_groups``."""
    from store.permissions import map_idp_groups

    result: Any = _KEEP
    for op in body.Operations:
        path = (op.path or "").lower()
        if path.startswith("roles"):
            v = op.value
        elif not path and isinstance(op.value, dict) and "roles" in op.value:
            v = op.value["roles"]
        else:
            continue
        if op.op.lower() == "remove":
            result = None
            continue
        names = _role_names(v)
        result = map_idp_groups(names) if names else None
        if names and result is None:
            raise _err(400, "No role in that list names a job: use operator, technician, supervisor, engineer, "
                            "manager, quality or controls")
    return result


def _wants_active(body: PatchBody) -> Optional[bool]:
    """The new ``active`` value in a PATCH: Entra sends path 'active', Okta sends a value object. None: not asked."""
    result: Optional[bool] = None
    for op in body.Operations:
        if op.op.lower() not in ("replace", "add"):
            continue
        v = op.value
        if (op.path or "").lower() == "active":
            val = v
        elif isinstance(v, dict) and "active" in v:
            val = v["active"]
        else:
            continue
        if isinstance(val, str) and val.lower() in ("true", "false"):      # Entra sends the strings
            val = val.lower() == "true"
        if not isinstance(val, bool):
            raise _err(400, "active must be true or false")
        result = val
    return result


@router.patch("/Users/{user_id}")
def patch_user(user_id: str, body: PatchBody, principal=Depends(require("plant:write"))) -> dict:
    from store import scim, tenants

    _service(principal)
    uid = _user_id(user_id)
    active, job = _wants_active(body), _wants_job(body)
    if active is None and job is _KEEP:
        raise _err(400, "Only changing active or roles is supported")
    if job is not _KEEP:
        with _session() as s:
            if not tenants.set_job_from_idp(s, principal.tenant_id, uid, job):
                raise _err(404, "No such user")
            u = scim.get(s, principal.tenant_id, uid)
        log.info("scim job changed", extra={"job": job or "none"})
    return _out(u) if active is None else _apply(principal, uid, active)


@router.delete("/Users/{user_id}", status_code=204, response_class=Response)
def delete_user(user_id: str, principal=Depends(require("plant:write"))) -> Response:
    _service(principal)
    _apply(principal, _user_id(user_id), False)
    return Response(status_code=204)


@router.post("/Users", status_code=501)
def create_user(principal=Depends(require("plant:write"))) -> dict:
    _service(principal)
    raise _err(501, "People join through an invite or their first single sign-on; SCIM only removes access")


__all__ = ["router"]
