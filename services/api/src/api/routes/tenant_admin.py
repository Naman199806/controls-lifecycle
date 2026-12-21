"""Pilot hardening (brief 111): SSO settings, tenant export with a signed link, tenant deletion requests.

GET    /auth/sso/discover?email=&redirect_to=   public, before sign-in: does this address use SSO? Provider,
                                                "required", and the Supabase authorize URL. Never the tenant.
GET    /settings/security/sso                   the tenant's SSO settings (any member reads)
PUT    /settings/security/sso                   owner/admin: {provider, domain, enforced}
DELETE /settings/security/sso                   owner/admin: SSO off, email sign-in only
POST   /tenant/exports                          owner/admin: full export, built by the worker (brief 303) -> 202
GET    /tenant/exports                          owner/admin: recent exports, with a signed link while valid
GET    /tenant/exports/{id}                     owner/admin: one export
GET    /tenant/exports/{id}/download?t=&e=&s=   the signed link itself (no session needed; expires in 7 days)
POST   /tenant/deletion-requests                owner/admin: {reason, confirm_name} -> pending
POST   /tenant/deletion-requests/{id}/approve   a SECOND owner/admin; the 7-day hold starts (brief 303)
GET    /tenant/deletion-requests                owner/admin
POST   /tenant/deletion-requests/{id}/cancel    owner/admin, while pending

The audit trail export by date range is GET /audit/export.csv?since=&until= (brief 101); the security page
links to it. Every request here is audited twice: the API middleware row and the database trigger row.

Only signed-in people manage these (an API key gets 403). Turning "SSO required" on is refused unless the
admin is signed in through that provider with an address in the domain, so a typo cannot lock everyone out.
Read-only toward plant systems; no AI.
"""
from __future__ import annotations

import hmac
import itertools
import logging
import os
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..core import get_request_id
from ..core import sso as sso_core
from ..core.auth import Principal
from ..db import get_engine, tenant_db
from ..deps import require
from store import tenant_export

router = APIRouter(tags=["tenant-admin"])
log = logging.getLogger("api.tenant_admin")

DEV_LINK_SECRET = tenant_export.DEV_LINK_SECRET     # APP_ENV dev/test only

Provider = Literal["azure", "google", "saml", "oidc"]


# ---- schemas -------------------------------------------------------------------------------------------

class ProviderOut(BaseModel):
    id: Provider
    name: str


class SsoDiscoverOut(BaseModel):
    sso: bool
    provider: Optional[Provider] = None
    provider_name: Optional[str] = None
    enforced: bool = False
    authorize_url: Optional[str] = Field(default=None, description="Supabase /auth/v1/authorize URL to start "
                                                                   "sign-in; null when SUPABASE_URL is not set")


class SsoSettingsOut(BaseModel):
    configured: bool
    provider: Optional[Provider] = None
    provider_name: Optional[str] = None
    domain: Optional[str] = None
    enforced: bool = False
    updated_by: Optional[UUID] = None
    updated_at: Optional[datetime] = None
    providers: list[ProviderOut]
    session_sso: bool = Field(description="True when your current session signed in through an identity provider")
    session_email: Optional[str] = None


class SsoSettingsIn(BaseModel):
    provider: Provider
    domain: str = Field(min_length=3, max_length=253)
    enforced: bool = False


class ExportOut(BaseModel):
    id: UUID
    status: Literal["pending", "ready", "failed"]
    requested_by: Optional[UUID]
    requested_at: datetime
    ready_at: Optional[datetime]
    expires_at: Optional[datetime]
    expired: bool
    size_bytes: Optional[int]
    table_count: Optional[int]
    file_count: Optional[int]
    error: Optional[str]
    downloads: int
    download_url: Optional[str] = Field(default=None, description="Signed, expiring link (relative to the API)")


class ExportList(BaseModel):
    items: list[ExportOut]


class DeletionIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    confirm_name: str = Field(min_length=1, max_length=200, description="The organization name, typed exactly")


class DeletionOut(BaseModel):
    id: UUID
    status: Literal["pending", "cancelled", "executed"]
    requested_by: Optional[UUID]
    reason: str
    requested_at: datetime
    hold_until: datetime
    cancelled_by: Optional[UUID]
    cancelled_at: Optional[datetime]
    approved_by: Optional[UUID] = None
    approved_at: Optional[datetime] = Field(default=None, description="When a second owner or admin approved; the "
                                                                      "7-day hold runs from then")
    you_requested: bool = Field(default=False, description="True when you asked: someone else has to approve")


class DeletionList(BaseModel):
    items: list[DeletionOut]


# ---- helpers -------------------------------------------------------------------------------------------

def _signed_in(principal: Principal) -> Principal:
    if principal.kind != "user":
        raise HTTPException(403, "Security, export and deletion are managed by a signed-in admin, not by an API key")
    return principal


def _providers() -> list[ProviderOut]:
    return [ProviderOut(id=k, name=v) for k, v in sso_core.PROVIDERS.items()]  # type: ignore[arg-type]


def _sso_out(cfg, principal: Principal) -> SsoSettingsOut:
    base = dict(providers=_providers(), session_sso=principal.sso, session_email=principal.email)
    if cfg is None:
        return SsoSettingsOut(configured=False, **base)
    return SsoSettingsOut(configured=True, provider=cfg.provider, provider_name=cfg.provider_label,
                          domain=cfg.domain, enforced=cfg.enforced, updated_by=cfg.updated_by,
                          updated_at=cfg.updated_at, **base)


def link_secret(env=None) -> str | None:
    """HMAC key for export links (``store.tenant_export.link_secret``; the worker signs with the same one)."""
    return tenant_export.link_secret(os.environ if env is None else env)


sign_link = tenant_export.sign_link


def _sig(secret: str, tenant_id: str, export_id: str, expires: int) -> str:
    return tenant_export.signature(secret, tenant_id, export_id, expires)


def verify_link(tenant_id: str, export_id: str, expires: int, sig: str, secret: str, now: float | None = None) -> bool:
    if not hmac.compare_digest(_sig(secret, tenant_id, export_id, expires), sig or ""):
        return False
    return (now if now is not None else datetime.now(timezone.utc).timestamp()) < expires


def _export_out(e, principal: Principal) -> ExportOut:
    expired = e.expired()
    url = None
    if e.status == "ready" and not expired:
        secret = link_secret()
        if secret:
            url = sign_link(str(principal.tenant_id), str(e.id), e.expires_at, secret)
    return ExportOut(id=e.id, status=e.status, requested_by=e.requested_by, requested_at=e.requested_at,
                     ready_at=e.ready_at, expires_at=e.expires_at, expired=expired, size_bytes=e.size_bytes,
                     table_count=e.table_count, file_count=e.file_count, error=e.error, downloads=e.downloads,
                     download_url=url)


def _deletion_out(d, principal: Principal | None = None) -> DeletionOut:
    return DeletionOut(id=d.id, status=d.status, requested_by=d.requested_by, reason=d.reason,
                       requested_at=d.requested_at, hold_until=d.hold_until, cancelled_by=d.cancelled_by,
                       cancelled_at=d.cancelled_at, approved_by=d.approved_by, approved_at=d.approved_at,
                       you_requested=principal is not None and str(d.requested_by) == str(principal.user_id))


# ---- SSO -----------------------------------------------------------------------------------------------

@router.get("/auth/sso/discover", response_model=SsoDiscoverOut)
def sso_discover(email: str = Query(min_length=3, max_length=320),
                 redirect_to: Optional[str] = Query(default=None, max_length=2000)) -> SsoDiscoverOut:
    """Public: the sign-in page asks this before showing the password field."""
    from store import service_session, tenant_admin

    domain = tenant_admin.email_domain(email)
    if domain is None:
        return SsoDiscoverOut(sso=False)
    try:
        engine = get_engine()
    except HTTPException:                         # no database: email sign-in only
        return SsoDiscoverOut(sso=False)
    with service_session(engine) as s:
        found = tenant_admin.discover(s, domain)
    if found is None:
        return SsoDiscoverOut(sso=False)
    base = sso_core.supabase_url_from_env()
    url = sso_core.authorize_url(base, found.provider, domain=domain, email=email.strip(),
                                 redirect_to=redirect_to) if base and found.provider not in sso_core.ENTERPRISE_PROVIDERS \
        else None            # SAML / OIDC providers start with POST {supabase}/auth/v1/sso (sso_core.enterprise_start)
    return SsoDiscoverOut(sso=True, provider=found.provider, provider_name=sso_core.PROVIDERS[found.provider],
                          enforced=found.enforced, authorize_url=url)


@router.get("/settings/security/sso", response_model=SsoSettingsOut)
def get_sso_settings(principal=Depends(require("plant:read"))) -> SsoSettingsOut:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        return _sso_out(tenant_admin.get_sso(s), principal)


@router.put("/settings/security/sso", response_model=SsoSettingsOut)
def put_sso_settings(body: SsoSettingsIn, principal=Depends(require("plant:write"))) -> SsoSettingsOut:
    from store import tenant_admin

    _signed_in(principal)
    domain = tenant_admin.normalize_domain(body.domain)
    if body.enforced:
        session_domain = (principal.email or "").rpartition("@")[2].lower()
        if not principal.sso or session_domain != domain:
            raise HTTPException(409, f"Sign in with {sso_core.PROVIDERS[body.provider]} using an @{domain} address "
                                     "before you make single sign-on required, so nobody gets locked out")
    with tenant_db(principal) as s:
        cfg = tenant_admin.put_sso(s, provider=body.provider, domain=domain, enforced=body.enforced)
    sso_core.invalidate_cached_policy(str(principal.tenant_id))
    return _sso_out(cfg, principal)


@router.delete("/settings/security/sso", status_code=204, response_class=Response)
def delete_sso_settings(principal=Depends(require("plant:write"))) -> Response:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        tenant_admin.delete_sso(s)
    sso_core.invalidate_cached_policy(str(principal.tenant_id))
    return Response(status_code=204)


# ---- export --------------------------------------------------------------------------------------------

@router.post("/tenant/exports", response_model=ExportOut, status_code=202)
def request_export(principal=Depends(require("plant:write"))) -> ExportOut:
    from jobqueue import submit
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        e = tenant_admin.request_export(s)
    try:
        submit("tenant_export", {"export_id": str(e.id), "user_id": str(principal.user_id), "email": principal.email},
               request_id=get_request_id() or "", tenant_id=str(principal.tenant_id))
    except Exception as exc:  # noqa: BLE001 - the queue is down: say so on the request, not "preparing" for ever
        log.warning("tenant export not queued", extra={"error": type(exc).__name__})
        with tenant_db(principal) as s:
            tenant_admin.fail_export(s, e.id, "export could not be queued; try again")
        raise HTTPException(503, "The export could not be started. Try again in a minute.") from None
    return _export_out(e, principal)


@router.get("/tenant/exports", response_model=ExportList)
def list_exports(limit: int = Query(default=20, ge=1, le=50), principal=Depends(require("plant:read"))) -> ExportList:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        return ExportList(items=[_export_out(e, principal) for e in tenant_admin.list_exports(s, limit)])


@router.get("/tenant/exports/{export_id}", response_model=ExportOut)
def get_export(export_id: UUID, principal=Depends(require("plant:read"))) -> ExportOut:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        return _export_out(tenant_admin.get_export(s, export_id), principal)


@router.get("/tenant/exports/{export_id}/download", response_class=Response,
            responses={200: {"content": {"application/zip": {}}, "description": "The export zip"},
                       403: {"description": "Bad signature"}, 410: {"description": "Link expired"}})
def download_export(export_id: UUID, t: UUID = Query(description="Tenant id"),
                    e: int = Query(description="Expiry, Unix seconds"),
                    s: str = Query(min_length=64, max_length=64, description="HMAC-SHA256 signature")) -> Response:
    """The signed link is the credential (a browser download cannot carry the session header). It names one
    tenant and one export, and stops working at its expiry; every download is counted and audited."""
    from jobqueue import get_documents
    from store import service_session, tenant_admin
    from store.errors import StoreInvalidTransition

    secret = link_secret()
    if not secret or not hmac.compare_digest(_sig(secret, str(t), str(export_id), e), s):
        raise HTTPException(403, "This download link is not valid")
    if datetime.now(timezone.utc).timestamp() >= e:
        raise HTTPException(410, "This download link has expired; ask for a new export")
    try:
        with service_session(get_engine()) as ss:
            rec = tenant_admin.export_for_download(ss, t, export_id)
    except StoreInvalidTransition:
        raise HTTPException(410, "This download link has expired; ask for a new export") from None
    chunks = tenant_export.read_file(get_documents(), str(t), rec.storage_ref)     # an export can be gigabytes
    try:
        first = next(chunks, b"")
    except Exception:  # noqa: BLE001 - the file is gone from storage
        raise HTTPException(404, "This export file is no longer stored; ask for a new export") from None
    stamp = rec.ready_at.strftime("%Y%m%d-%H%M%S") if rec.ready_at else "export"
    return StreamingResponse(itertools.chain([first], chunks), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="tenant-export-{stamp}.zip"', "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer"})


# ---- deletion ------------------------------------------------------------------------------------------

@router.post("/tenant/deletion-requests", response_model=DeletionOut, status_code=201)
def request_deletion(body: DeletionIn, principal=Depends(require("plant:write"))) -> DeletionOut:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        d = tenant_admin.request_deletion(s, reason=body.reason, confirm_name=body.confirm_name)
    log.info("tenant deletion requested", extra={"hold_until": d.hold_until.isoformat()})
    return _deletion_out(d, principal)


@router.get("/tenant/deletion-requests", response_model=DeletionList)
def list_deletions(principal=Depends(require("plant:read"))) -> DeletionList:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        return DeletionList(items=[_deletion_out(d, principal) for d in tenant_admin.list_deletions(s)])


@router.post("/tenant/deletion-requests/{request_id}/cancel", response_model=DeletionOut)
def cancel_deletion(request_id: UUID, principal=Depends(require("plant:write"))) -> DeletionOut:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        return _deletion_out(tenant_admin.cancel_deletion(s, request_id), principal)


@router.post("/tenant/deletion-requests/{request_id}/approve", response_model=DeletionOut)
def approve_deletion(request_id: UUID, principal=Depends(require("plant:write"))) -> DeletionOut:
    """The second person (brief 303). The database refuses the requester, and starts the 7-day hold."""
    from store import tenant_delete

    with tenant_db(_signed_in(principal)) as s:
        d = tenant_delete.approve(s, request_id)
    log.info("tenant deletion approved", extra={"hold_until": d.hold_until.isoformat()})
    return _deletion_out(d, principal)


__all__ = ["link_secret", "router", "sign_link", "verify_link"]
