"""Tenant onboarding and members (brief 40).

  POST   /tenants                          create a tenant; the caller becomes its owner
  GET    /tenants/me                       the caller's tenants, with role
  GET    /tenants/active                   the tenant this request acts in (see resolve_active_tenant)
  GET    /tenants/{id}/members             members with names (any member may list); emails for owner/admin
  PATCH  /tenants/{id}/members/{user_id}   owner/admin change a job or line; you may change your own name
  POST   /tenants/{id}/invites             owner/admin invite {email, role, job?, line_id?} -> token shown once
  GET    /tenants/{id}/invites             owner/admin: invites not yet accepted
  DELETE /tenants/{id}/invites/{invite_id} owner/admin: the link stops working
  POST   /invites/{token}/accept           the signed-in user joins the invite's tenant, with its job and line
  DELETE /tenants/{id}/members/{user_id}   owner/admin remove; anyone may leave; never the last owner

These routes need a signed-in *user* but not a tenant: on first sign-in the JWT has no
`app_metadata.tenant_id` yet, so `signed_in` accepts a valid JWT without that claim (signature,
exp, aud and iss are still checked). API keys (service principals) get 403. Membership writes run
in a service session; store.tenants checks the caller's role itself before each change.
See docs/auth.md ("Active tenant").
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from ..core.auth import Authenticator, get_authenticator
from ..core.settings import get_settings
from ..schemas.tenants import (
    ActiveTenant, InviteAcceptIn, InviteCreate, InviteCreated, InviteOut, InvitePage, MemberOut, MemberPage,
    MemberPatch, TenantCreate, TenantList, TenantOut,
)

log = logging.getLogger("api.tenants")

MAX_PAGE = 200
TENANT_HEADER = "X-Tenant-ID"


# ---- who is calling ------------------------------------------------------------------------

@dataclass(frozen=True)
class Caller:
    user_id: str
    claim_tenant_id: str | None  # app_metadata.tenant_id when the JWT carries it


def _uuid_or_none(v: Any) -> str | None:
    try:
        return str(UUID(str(v)))
    except (ValueError, TypeError):
        return None


def _claims_without_tenant(authn: Authenticator, request: Request) -> dict | None:
    """Verified JWT claims for a token that only lacks the tenant claim; None otherwise."""
    from ..core import auth as core_auth

    cfg = authn.config
    scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip() or not (cfg.jwt_secret or cfg.jwks_url):
        return None
    try:
        if cfg.jwt_secret:
            claims = core_auth._decode_hs256(token.strip(), cfg.jwt_secret)
        else:
            claims = core_auth._decode_jwks(token.strip(), cfg.jwks_url, cfg.jwt_audience, cfg.jwt_issuer)
        core_auth._check_claims(claims, cfg)
    except core_auth._Invalid:
        return None
    return claims


def signed_in(request: Request, authn: Authenticator = Depends(get_authenticator)) -> Caller:
    """A signed-in user, with or without a tenant claim. 401 if unknown, 403 for API keys."""
    try:
        p = authn.authenticate(request)
        kind, user_id, claim_tenant = p.kind, p.user_id, None if p.from_membership else p.tenant_id
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        claims = _claims_without_tenant(authn, request)
        if claims is None:
            raise
        kind, user_id, claim_tenant = "user", claims.get("sub"), None
    if kind != "user":
        raise HTTPException(403, "Tenants are managed by a signed-in user, not by a key")
    uid = _uuid_or_none(user_id)
    if uid is None:
        raise HTTPException(403, "Tenants are managed by a signed-in user")
    request.state.user_id = uid
    return Caller(user_id=uid, claim_tenant_id=_uuid_or_none(claim_tenant))


# ---- repository ----------------------------------------------------------------------------

class TenantRepo(Protocol):
    def create(self, name: str, owner: str) -> Any: ...
    def list_for_user(self, user_id: str) -> list: ...
    def get_role(self, tenant_id: str, user_id: str) -> str | None: ...
    def list_members(self, tenant_id: str, actor: str, cursor: str | None, limit: int) -> Any: ...
    def create_invite(self, tenant_id: str, actor: str, email: str, role: str, job: str | None,
                      line_id: str | None) -> tuple[Any, str]: ...
    def list_invites(self, tenant_id: str, actor: str, cursor: str | None, limit: int) -> Any: ...
    def revoke_invite(self, tenant_id: str, actor: str, invite_id: str) -> None: ...
    def accept_invite(self, token: str, user_id: str, name: str | None) -> Any: ...
    def update_member(self, tenant_id: str, actor: str, user_id: str, job: str | None, line_id: str | None,
                      name: str | None) -> None: ...
    def remove_member(self, tenant_id: str, actor: str, user_id: str) -> None: ...


class StoreTenantRepo:
    """store.tenants, each call in its own service session (one transaction)."""

    def __init__(self, engine):
        self._engine = engine

    def _run(self, fn: Callable):
        from store import service_session

        with service_session(self._engine) as s:
            return fn(s)

    def create(self, name, owner):
        from store import tenants
        return self._run(lambda s: tenants.create(s, name, owner))

    def list_for_user(self, user_id):
        from store import tenants
        return self._run(lambda s: tenants.list_for_user(s, user_id))

    def get_role(self, tenant_id, user_id):
        from store import tenants
        return self._run(lambda s: tenants.get_role(s, tenant_id, user_id))

    def list_members(self, tenant_id, actor, cursor, limit):
        from store import tenants
        return self._run(lambda s: tenants.list_members(s, tenant_id, actor, cursor=cursor, limit=limit))

    def create_invite(self, tenant_id, actor, email, role, job, line_id):
        from store import tenants
        return self._run(lambda s: tenants.create_invite(s, tenant_id, actor, email, role, job=job, line_id=line_id))

    def list_invites(self, tenant_id, actor, cursor, limit):
        from store import tenants
        return self._run(lambda s: tenants.list_invites(s, tenant_id, actor, cursor=cursor, limit=limit))

    def revoke_invite(self, tenant_id, actor, invite_id):
        from store import tenants
        return self._run(lambda s: tenants.revoke_invite(s, tenant_id, actor, invite_id))

    def accept_invite(self, token, user_id, name):
        from store import tenants
        return self._run(lambda s: tenants.accept_invite(s, token, user_id, name=name))

    def update_member(self, tenant_id, actor, user_id, job, line_id, name):
        from store import tenants
        return self._run(lambda s: tenants.update_member(s, tenant_id, actor, user_id, job=job, line_id=line_id,
                                                         name=name))

    def remove_member(self, tenant_id, actor, user_id):
        from store import tenants
        return self._run(lambda s: tenants.remove_member(s, tenant_id, actor, user_id))


@lru_cache(maxsize=4)
def _engine_for(url: str):
    from store import make_engine
    return make_engine(url)


def get_tenant_repo() -> TenantRepo:
    url = get_settings().DATABASE_URL
    if not url:
        raise HTTPException(503, "Database not configured")
    return StoreTenantRepo(_engine_for(url))


# Store errors matched by code, so store internals stay out of the API layer.
_STORE_STATUS = {
    "STORE_FORBIDDEN": 403,
    "STORE_NOT_FOUND": 404,
    "STORE_LAST_OWNER": 409,
    "STORE_INVALID_TRANSITION": 409,
    "STORE_INVALID_INPUT": 422,
    "STORE_INVALID_CURSOR": 400,
}


def _store_call(fn: Callable):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - re-raised unless it is a known store error
        status = _STORE_STATUS.get(getattr(exc, "code", None) or "")
        if status is None:
            raise
        raise HTTPException(status, str(exc)) from None


# ---- active tenant -------------------------------------------------------------------------

def resolve_active_tenant(caller: Caller, header_tenant: str | None,
                          role_of: Callable[[str, str], str | None]) -> tuple[str, str, str]:
    """(tenant_id, role, source) for a request.

    The JWT claim `app_metadata.tenant_id` wins when present. Otherwise the `X-Tenant-ID` header is
    used, and only if the caller is a member of that tenant (403 otherwise). Neither: 400.
    """
    if caller.claim_tenant_id:
        tenant, source = caller.claim_tenant_id, "jwt"
    elif header_tenant:
        tenant, source = _uuid_or_none(header_tenant.strip()), "header"
        if tenant is None:
            raise HTTPException(403, "Not a member of this tenant")
    else:
        raise HTTPException(400, f"No active tenant: sign in to a tenant or send {TENANT_HEADER}")
    role = role_of(tenant, caller.user_id)
    if role is None:
        raise HTTPException(403, "Not a member of this tenant")
    return tenant, role, source


# ---- routes --------------------------------------------------------------------------------

router = APIRouter(tags=["tenants"])


def _str(v: Any) -> str | None:
    return None if v is None else str(v)


def _membership_out(m) -> TenantOut:
    return TenantOut(id=str(m.tenant_id), name=m.tenant_name, role=m.role, job=m.job, line_id=_str(m.line_id))


def _invite_out(inv) -> InviteOut:
    return InviteOut(id=str(inv.id), tenant_id=str(inv.tenant_id), email=inv.email, role=inv.role,
                     expires_at=inv.expires_at, job=inv.job, line_id=_str(inv.line_id))


@router.post("/tenants", response_model=TenantOut, status_code=201, response_model_exclude_none=True)
def create_tenant(body: TenantCreate, caller: Caller = Depends(signed_in),
                  repo: TenantRepo = Depends(get_tenant_repo)) -> TenantOut:
    t = _store_call(lambda: repo.create(body.name, caller.user_id))
    log.info("tenant created", extra={"tenant_id": str(t.id)})
    return TenantOut(id=str(t.id), name=t.name, role="owner")


@router.get("/tenants/me", response_model=TenantList, response_model_exclude_none=True)
def my_tenants(caller: Caller = Depends(signed_in), repo: TenantRepo = Depends(get_tenant_repo)) -> TenantList:
    return TenantList(items=[_membership_out(m) for m in _store_call(lambda: repo.list_for_user(caller.user_id))])


@router.get("/tenants/active", response_model=ActiveTenant)
def active_tenant(caller: Caller = Depends(signed_in), repo: TenantRepo = Depends(get_tenant_repo),
                  x_tenant_id: str | None = Header(default=None, alias=TENANT_HEADER)) -> ActiveTenant:
    tenant, role, source = resolve_active_tenant(caller, x_tenant_id, repo.get_role)
    return ActiveTenant(tenant_id=tenant, role=role, source=source)


@router.get("/tenants/{tenant_id}/members", response_model=MemberPage)
def list_members(tenant_id: UUID, cursor: str | None = None, limit: int = Query(50, ge=1, le=MAX_PAGE),
                 caller: Caller = Depends(signed_in), repo: TenantRepo = Depends(get_tenant_repo)) -> MemberPage:
    page = _store_call(lambda: repo.list_members(str(tenant_id), caller.user_id, cursor, limit))
    return MemberPage(items=[MemberOut(user_id=str(m.user_id), role=m.role, name=m.name, email=m.email, job=m.job,
                                       line_id=_str(m.line_id)) for m in page.items],
                      next_cursor=page.next_cursor)


@router.patch("/tenants/{tenant_id}/members/{user_id}", status_code=204)
def update_member(tenant_id: UUID, user_id: UUID, body: MemberPatch, caller: Caller = Depends(signed_in),
                  repo: TenantRepo = Depends(get_tenant_repo)) -> Response:
    _store_call(lambda: repo.update_member(str(tenant_id), caller.user_id, str(user_id), body.job, body.line_id,
                                           body.name))
    log.info("member changed", extra={"tenant_id": str(tenant_id), "member_id": str(user_id), "job": body.job})
    return Response(status_code=204)


@router.post("/tenants/{tenant_id}/invites", response_model=InviteCreated, status_code=201)
def create_invite(tenant_id: UUID, body: InviteCreate, caller: Caller = Depends(signed_in),
                  repo: TenantRepo = Depends(get_tenant_repo)) -> InviteCreated:
    inv, token = _store_call(lambda: repo.create_invite(str(tenant_id), caller.user_id, body.email, body.role,
                                                        body.job, body.line_id))
    log.info("invite created", extra={"tenant_id": str(tenant_id), "invite_id": str(inv.id)})
    return InviteCreated(token=token, invite=_invite_out(inv))


@router.get("/tenants/{tenant_id}/invites", response_model=InvitePage)
def list_invites(tenant_id: UUID, cursor: str | None = None, limit: int = Query(50, ge=1, le=MAX_PAGE),
                 caller: Caller = Depends(signed_in), repo: TenantRepo = Depends(get_tenant_repo)) -> InvitePage:
    page = _store_call(lambda: repo.list_invites(str(tenant_id), caller.user_id, cursor, limit))
    return InvitePage(items=[_invite_out(i) for i in page.items], next_cursor=page.next_cursor)


@router.delete("/tenants/{tenant_id}/invites/{invite_id}", status_code=204)
def revoke_invite(tenant_id: UUID, invite_id: UUID, caller: Caller = Depends(signed_in),
                  repo: TenantRepo = Depends(get_tenant_repo)) -> Response:
    _store_call(lambda: repo.revoke_invite(str(tenant_id), caller.user_id, str(invite_id)))
    log.info("invite cancelled", extra={"tenant_id": str(tenant_id), "invite_id": str(invite_id)})
    return Response(status_code=204)


@router.post("/invites/{token}/accept", response_model=TenantOut, response_model_exclude_none=True)
def accept_invite(token: str, body: InviteAcceptIn | None = None, caller: Caller = Depends(signed_in),
                  repo: TenantRepo = Depends(get_tenant_repo)) -> TenantOut:
    m = _store_call(lambda: repo.accept_invite(token, caller.user_id, body.name if body else None))
    log.info("invite accepted", extra={"tenant_id": str(m.tenant_id)})
    return _membership_out(m)


@router.delete("/tenants/{tenant_id}/members/{user_id}", status_code=204)
def remove_member(tenant_id: UUID, user_id: UUID, caller: Caller = Depends(signed_in),
                  repo: TenantRepo = Depends(get_tenant_repo)) -> Response:
    _store_call(lambda: repo.remove_member(str(tenant_id), caller.user_id, str(user_id)))
    log.info("member removed", extra={"tenant_id": str(tenant_id), "member_id": str(user_id)})
    return Response(status_code=204)


__all__ = ["Caller", "StoreTenantRepo", "TenantRepo", "get_tenant_repo", "resolve_active_tenant",
           "router", "signed_in"]
