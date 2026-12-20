"""Pilot hardening (brief 111): SSO settings, tenant export with a signed link, tenant deletion requests.

GET    /auth/sso/discover?email=&redirect_to=   public, before sign-in: does this address use SSO? Provider,
                                                "required", and the Supabase authorize URL. Never the tenant.
GET    /settings/security/sso                   the tenant's SSO settings (any member reads)
PUT    /settings/security/sso                   owner/admin: {provider, domain, enforced}
DELETE /settings/security/sso                   owner/admin: SSO off, email sign-in only
POST   /tenant/exports                          owner/admin: full export (zip of CSV + JSON + uploaded files) -> 202
GET    /tenant/exports                          owner/admin: recent exports, with a signed link while valid
GET    /tenant/exports/{id}                     owner/admin: one export
GET    /tenant/exports/{id}/download?t=&e=&s=   the signed link itself (no session needed; expires in 24 h)
POST   /tenant/deletion-requests                owner/admin: {reason, confirm_name} -> pending, 7-day hold
GET    /tenant/deletion-requests                owner/admin
POST   /tenant/deletion-requests/{id}/cancel    owner/admin, while pending

The audit trail export by date range is GET /audit/export.csv?since=&until= (brief 101); the security page
links to it. Every request here is audited twice: the API middleware row and the database trigger row.

Only signed-in people manage these (an API key gets 403). Turning "SSO required" on is refused unless the
admin is signed in through that provider with an address in the domain, so a typo cannot lock everyone out.
Read-only toward plant systems; no AI.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import os
import zipfile
from datetime import datetime, timezone
from typing import Literal, Optional
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from ..core import sso as sso_core
from ..core.auth import Principal
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["tenant-admin"])
log = logging.getLogger("api.tenant_admin")

EXPORT_MAX_FILE_BYTES = 500 * 1024 * 1024          # uploaded files in one export; the rest are listed
DEV_LINK_SECRET = "dev-export-link-secret"          # APP_ENV dev/test only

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
    """HMAC key for export links: EXPORT_LINK_SECRET, else the Supabase JWT secret; a fixed key in dev/test."""
    e = os.environ if env is None else env
    s = (e.get("EXPORT_LINK_SECRET") or e.get("SUPABASE_JWT_SECRET") or "").strip()
    if s:
        return s
    return DEV_LINK_SECRET if e.get("APP_ENV", "prod") in ("dev", "test") else None


def _sig(secret: str, tenant_id: str, export_id: str, expires: int) -> str:
    msg = f"export:{tenant_id}:{export_id}:{expires}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def sign_link(tenant_id: str, export_id: str, expires_at: datetime, secret: str) -> str:
    exp = int(expires_at.timestamp())
    q = urlencode({"t": tenant_id, "e": exp, "s": _sig(secret, tenant_id, export_id, exp)})
    return f"/tenant/exports/{export_id}/download?{q}"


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


def _deletion_out(d) -> DeletionOut:
    return DeletionOut(id=d.id, status=d.status, requested_by=d.requested_by, reason=d.reason,
                       requested_at=d.requested_at, hold_until=d.hold_until, cancelled_by=d.cancelled_by,
                       cancelled_at=d.cancelled_at)


_README = """Tenant export
=============
Organization: {tenant_id}
Exported: {at} (UTC)

tables/<name>.json   every row of the table this organization owns, as a JSON array
tables/<name>.csv    the same rows as CSV (cells that a spreadsheet would run as a formula start with ')
files/               uploaded files (exports, manuals, photos), named <document id>_<file name>
manifest.json        row counts, files included or skipped, columns left out

Left out on purpose: credential hashes and secret references (manifest.json lists the columns).
This is a copy; the records stay in the system until the organization is deleted.
"""


def build_export_zip(principal: Principal) -> tuple[bytes, int, int]:
    """(zip bytes, table count, file count) of everything the caller's tenant owns (through RLS)."""
    from store import audit, tenant_admin

    with tenant_db(principal) as s:
        exp = audit.export_tenant(s)
    try:
        from jobqueue import get_documents
        docs = get_documents()
    except Exception:  # noqa: BLE001 - no object storage configured: tables only
        docs = None
    files: list[dict] = []
    included = 0
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", _README.format(tenant_id=principal.tenant_id, at=exp.exported_at.isoformat()))
        for table, data in sorted(exp.tables.items()):
            z.writestr(f"tables/{table}.json", json.dumps(data, indent=1, ensure_ascii=False))
            z.writestr(f"tables/{table}.csv", tenant_admin.table_csv(data))
        total = 0
        for d in exp.tables.get("document", []):
            entry = {"document_id": d.get("id"), "filename": d.get("filename"), "included": False}
            ref, size = d.get("storage_path") or d.get("storage_ref"), int(d.get("size_bytes") or 0)
            if docs is not None and ref and total + size <= EXPORT_MAX_FILE_BYTES:
                try:
                    data = docs.get(ref, str(principal.tenant_id))
                    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(d.get("filename")))
                    z.writestr(f"files/{d.get('id')}_{safe[:120]}", data)
                    total += len(data)
                    entry["included"] = True
                    included += 1
                except Exception:  # noqa: BLE001 - missing in storage: listed as not included
                    pass
            files.append(entry)
        z.writestr("manifest.json", json.dumps({
            "exported_at": exp.exported_at.isoformat(), "tenant_id": str(principal.tenant_id),
            "tables": {t: len(v) for t, v in sorted(exp.tables.items())}, "truncated": exp.truncated,
            "dropped_columns": exp.dropped_columns, "files": files, "files_cap_bytes": EXPORT_MAX_FILE_BYTES,
        }, indent=1))
    return buf.getvalue(), len(exp.tables), included


def run_export(principal: Principal, export_id: UUID) -> None:
    """Build the zip, put it in object storage, mark the request ready (or failed). Runs after the 202."""
    from jobqueue import get_documents
    from store import tenant_admin

    try:
        data, tables, files = build_export_zip(principal)
        ref = tenant_admin.export_storage_ref(export_id)
        get_documents().put(ref, str(principal.tenant_id), data)
        with tenant_db(principal) as s:
            tenant_admin.complete_export(s, export_id, storage_ref=ref, size_bytes=len(data), table_count=tables,
                                         file_count=files)
        log.info("tenant export ready", extra={"bytes": len(data), "tables": tables, "files": files})
    except Exception as e:  # noqa: BLE001 - recorded on the request; never a stack trace to the client
        log.warning("tenant export failed", extra={"error": type(e).__name__})
        with tenant_db(principal) as s:
            tenant_admin.fail_export(s, export_id, f"export failed ({type(e).__name__})")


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
def request_export(background: BackgroundTasks, principal=Depends(require("plant:write"))) -> ExportOut:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        e = tenant_admin.request_export(s)
    background.add_task(run_export, principal, e.id)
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
    data = get_documents().get(rec.storage_ref, str(t))
    stamp = rec.ready_at.strftime("%Y%m%d-%H%M%S") if rec.ready_at else "export"
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="tenant-export-{stamp}.zip"', "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer"})


# ---- deletion ------------------------------------------------------------------------------------------

@router.post("/tenant/deletion-requests", response_model=DeletionOut, status_code=201)
def request_deletion(body: DeletionIn, principal=Depends(require("plant:write"))) -> DeletionOut:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        d = tenant_admin.request_deletion(s, reason=body.reason, confirm_name=body.confirm_name)
    log.info("tenant deletion requested", extra={"hold_until": d.hold_until.isoformat()})
    return _deletion_out(d)


@router.get("/tenant/deletion-requests", response_model=DeletionList)
def list_deletions(principal=Depends(require("plant:read"))) -> DeletionList:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        return DeletionList(items=[_deletion_out(d) for d in tenant_admin.list_deletions(s)])


@router.post("/tenant/deletion-requests/{request_id}/cancel", response_model=DeletionOut)
def cancel_deletion(request_id: UUID, principal=Depends(require("plant:write"))) -> DeletionOut:
    from store import tenant_admin

    with tenant_db(_signed_in(principal)) as s:
        return _deletion_out(tenant_admin.cancel_deletion(s, request_id))


__all__ = ["build_export_zip", "link_secret", "router", "run_export", "sign_link", "verify_link"]
