"""Pilot hardening (brief 111): per-tenant SSO settings, tenant export requests, deletion requests.

Tables come from db/migrations/0044_tenant_admin.sql. Every write here is owner/admin only: the module checks
the caller's role first (``STORE_FORBIDDEN``) and RLS checks it again (``my_admin_tenant_ids()``).

* SSO: :func:`get_sso` / :func:`put_sso` / :func:`delete_sso` for the tenant; :func:`discover` (service
  session, before sign-in) answers provider + enforced for an email domain and never the tenant id;
  :func:`sso_policy` (service session) is what the API's authenticator reads per tenant.
* Export: :func:`request_export` -> :func:`complete_export` / :func:`fail_export`; :func:`get_export`,
  :func:`list_exports`; :func:`export_for_download` (service session, after the API checked the signed link).
  :func:`table_csv` turns one exported table into formula-safe CSV.
* Deletion: :func:`request_deletion` (7-day hold, the database fixes the clock), :func:`cancel_deletion`,
  :func:`list_deletions`; :func:`due_deletions` + :func:`execute_deletion` (service role, after the hold)
  write ``tenant_deletion_log`` and then delete the tenant through ``store.audit.delete_tenant``.

Nothing here touches plant systems. No AI.
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from ._sql import Session, one_or_none, rows
from .audit import _uuid7, delete_tenant
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import ServiceSession, TenantSession
from .tenants import TenantForbidden

#: Supabase Auth provider id -> what the admin sees. Microsoft Entra ID is Supabase's ``azure`` provider.
PROVIDERS: dict[str, str] = {"azure": "Microsoft Entra ID", "google": "Google Workspace",
                             "saml": "SAML 2.0 (Entra ID, Okta, other)", "oidc": "OpenID Connect (Okta, other)"}
DELETION_HOLD = timedelta(days=7)
EXPORT_LINK_TTL = timedelta(hours=24)
MAX_EXPORT_TTL = timedelta(days=7)
MAX_REASON = 500
MAX_LIST = 50

#: Consumer mail domains cannot be claimed for SSO: anyone can get an address there.
PUBLIC_MAIL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
    "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "gmx.com", "gmx.de", "web.de",
    "yandex.com", "mail.com", "qq.com", "163.com",
})

_DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")


def _check(cond: bool, message: str, **details: Any) -> None:
    if not cond:
        raise StoreInvalidInput(message, details=details or None)


def _require_admin(s: TenantSession) -> None:
    r = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    if r is None or not r.ok:
        raise TenantForbidden("Only owners and admins manage security, export and deletion")


def normalize_domain(domain: str) -> str:
    """Lower-case, strip a leading ``@`` and the trailing dot; reject what is not a company domain."""
    d = (domain or "").strip().lower().lstrip("@").rstrip(".")
    _check(3 <= len(d) <= 253 and bool(_DOMAIN_RE.match(d)), "domain must look like plant.example.com", domain=domain)
    _check(d not in PUBLIC_MAIL_DOMAINS, "a public mail domain cannot be used for single sign-on", domain=d)
    return d


def email_domain(email: str) -> str | None:
    """The domain part of an email address, normalized, or None when it is not an address."""
    local, at, domain = (email or "").strip().rpartition("@")
    if not at or not local or not domain:
        return None
    try:
        return normalize_domain(domain)
    except StoreInvalidInput:
        return None


# ==== SSO ==============================================================================================

@dataclass(frozen=True)
class SsoConfig:
    provider: str
    domain: str
    enforced: bool
    updated_by: UUID | None
    updated_at: datetime

    @property
    def provider_label(self) -> str:
        return PROVIDERS.get(self.provider, self.provider)


@dataclass(frozen=True)
class SsoPolicy:
    """What the authenticator needs for one tenant (read with the service role, cached briefly by the API)."""
    provider: str
    domain: str
    enforced: bool


@dataclass(frozen=True)
class SsoDiscovery:
    provider: str
    enforced: bool


def _sso(r) -> SsoConfig:
    return SsoConfig(provider=r.provider, domain=r.domain, enforced=r.enforced, updated_by=r.updated_by,
                     updated_at=r.updated_at)


def get_sso(s: TenantSession) -> SsoConfig | None:
    r = one_or_none(s, "select provider, domain, enforced, updated_by, updated_at from tenant_sso_config "
                       "where tenant_id = :t", t=s.tenant_id)
    return _sso(r) if r is not None else None


def put_sso(s: TenantSession, *, provider: str, domain: str, enforced: bool) -> SsoConfig:
    """Set the tenant's provider, domain and "SSO required". Owner/admin only. A domain another tenant
    already claimed is a 409 (the message does not say which tenant)."""
    _require_admin(s)
    _check(provider in PROVIDERS, "provider must be one of: " + ", ".join(PROVIDERS), provider=provider)
    d = normalize_domain(domain)
    sp = s.conn.begin_nested()
    try:
        r = one_or_none(s, """
            insert into tenant_sso_config (tenant_id, provider, domain, enforced, updated_by, updated_at)
            values (:t, :p, :d, :e, :u, now())
            on conflict (tenant_id) do update
               set provider = excluded.provider, domain = excluded.domain, enforced = excluded.enforced,
                   updated_by = excluded.updated_by, updated_at = now()
            returning provider, domain, enforced, updated_by, updated_at""",
                        t=s.tenant_id, p=provider, d=d, e=bool(enforced), u=s.user_id)
        sp.commit()
    except IntegrityError as e:
        sp.rollback()
        if "tenant_sso_config_domain_uidx" in str(e.orig):
            raise StoreInvalidTransition("this domain is already used for single sign-on by another organization",
                                         details={"domain": d}) from None
        raise
    return _sso(r)


def delete_sso(s: TenantSession) -> bool:
    """Turn SSO off (email sign-in only). Owner/admin only."""
    _require_admin(s)
    r = one_or_none(s, "delete from tenant_sso_config where tenant_id = :t returning tenant_id", t=s.tenant_id)
    return r is not None


def discover(s: ServiceSession, domain: str) -> SsoDiscovery | None:
    """Before sign-in: does this email domain use SSO? Provider + enforced only, never the tenant."""
    try:
        d = normalize_domain(domain)
    except StoreInvalidInput:
        return None
    r = one_or_none(s, "select provider, enforced from sso_discover(:d)", d=d)
    return SsoDiscovery(r.provider, r.enforced) if r is not None else None


def sso_policy(s: ServiceSession, tenant_id: UUID | str) -> SsoPolicy | None:
    r = one_or_none(s, "select provider, domain, enforced from tenant_sso_config where tenant_id = :t",
                    t=UUID(str(tenant_id)))
    return SsoPolicy(r.provider, r.domain, r.enforced) if r is not None else None


# ==== export ===========================================================================================

EXPORT_STATUSES = ("pending", "ready", "failed")
_EXP_COLS = ("id, status, requested_by, requested_at, ready_at, expires_at, storage_ref, size_bytes, table_count, "
             "file_count, error, downloads")


@dataclass(frozen=True)
class ExportRequest:
    id: UUID
    status: str
    requested_by: UUID | None
    requested_at: datetime
    ready_at: datetime | None
    expires_at: datetime | None
    storage_ref: str | None
    size_bytes: int | None
    table_count: int | None
    file_count: int | None
    error: str | None
    downloads: int
    tenant_id: UUID | None = None

    def expired(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        return self.expires_at is not None and now >= self.expires_at


def _exp(r, tenant_id: UUID | None = None) -> ExportRequest:
    return ExportRequest(id=r.id, status=r.status, requested_by=r.requested_by, requested_at=r.requested_at,
                         ready_at=r.ready_at, expires_at=r.expires_at, storage_ref=r.storage_ref,
                         size_bytes=r.size_bytes, table_count=r.table_count, file_count=r.file_count, error=r.error,
                         downloads=r.downloads, tenant_id=tenant_id)


def export_storage_ref(export_id: UUID | str) -> str:
    """Where the zip lives in object storage; the document store puts it under the tenant's prefix."""
    return f"exports/{export_id}.zip"


def request_export(s: TenantSession) -> ExportRequest:
    _require_admin(s)
    r = one_or_none(s, f"""
        insert into export_request (id, tenant_id, requested_by) values (:i, :t, :u) returning {_EXP_COLS}""",
                    i=_uuid7(), t=s.tenant_id, u=s.user_id)
    return _exp(r, s.tenant_id)


def get_export(s: TenantSession, export_id: UUID) -> ExportRequest:
    _require_admin(s)
    r = one_or_none(s, f"select {_EXP_COLS} from export_request where id = :i", i=export_id)
    if r is None:
        raise StoreNotFound(f"export {export_id} not found", details={"table": "export_request", "id": str(export_id)})
    return _exp(r, s.tenant_id)


def list_exports(s: TenantSession, limit: int = 20) -> list[ExportRequest]:
    _require_admin(s)
    return [_exp(r, s.tenant_id) for r in rows(
        s, f"select {_EXP_COLS} from export_request order by id desc limit :n", n=max(1, min(limit, MAX_LIST)))]


def complete_export(s: TenantSession, export_id: UUID, *, storage_ref: str, size_bytes: int, table_count: int,
                    file_count: int, ttl: timedelta = EXPORT_LINK_TTL) -> ExportRequest:
    _check(timedelta(minutes=1) <= ttl <= MAX_EXPORT_TTL, "export link lifetime must be 1 minute to 7 days")
    _check(0 < len(storage_ref) <= 300, "storage_ref must be 1-300 characters")
    cur = get_export(s, export_id)
    if cur.status != "pending":
        raise StoreInvalidTransition(f"export is {cur.status}", details={"status": cur.status})
    r = one_or_none(s, f"""
        update export_request set status = 'ready', ready_at = now(), expires_at = now() + :ttl,
               storage_ref = :ref, size_bytes = :sz, table_count = :tc, file_count = :fc
         where id = :i returning {_EXP_COLS}""", i=export_id, ttl=ttl, ref=storage_ref, sz=size_bytes,
                    tc=table_count, fc=file_count)
    return _exp(r, s.tenant_id)


def fail_export(s: TenantSession, export_id: UUID, error: str) -> ExportRequest:
    cur = get_export(s, export_id)
    if cur.status != "pending":
        raise StoreInvalidTransition(f"export is {cur.status}", details={"status": cur.status})
    r = one_or_none(s, f"update export_request set status = 'failed', error = :e where id = :i returning {_EXP_COLS}",
                    i=export_id, e=(error or "failed")[:300])
    return _exp(r, s.tenant_id)


def export_for_download(s: ServiceSession, tenant_id: UUID | str, export_id: UUID | str,
                        now: datetime | None = None) -> ExportRequest:
    """Service role, after the API verified the signed link: the ready, unexpired export of that tenant.
    Counts the download. Anything else is not found (the caller answers 404 or 410)."""
    tid, eid = UUID(str(tenant_id)), UUID(str(export_id))
    r = one_or_none(s, f"select {_EXP_COLS} from export_request where id = :i and tenant_id = :t", i=eid, t=tid)
    if r is None or r.status != "ready":
        raise StoreNotFound("export not found", details={"table": "export_request", "id": str(eid)})
    exp = _exp(r, tid)
    if exp.expired(now):
        raise StoreInvalidTransition("this export link has expired; ask for a new export", details={"expired": True})
    one_or_none(s, "update export_request set downloads = downloads + 1 where id = :i returning id", i=eid)
    one_or_none(s, """
        insert into audit_log (tenant_id, user_id, action, source, target_table, target_id, detail)
        values (:t, null, 'export_request.downloaded', 'app', 'export_request', :i, '{"via": "signed link"}')
        returning id""", t=tid, i=str(eid))
    return exp


def _cell(v: Any) -> str:
    """Formula-safe CSV cell: values a spreadsheet would run (=, +, -, @, tab, CR) get a leading quote."""
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False, sort_keys=True)
    out = str(v)
    if out and out[0] in "=+-@\t\r":
        out = "'" + out
    return out


def table_csv(data: Sequence[dict[str, Any]]) -> str:
    """One exported table as CSV: header from the union of keys (first-seen order), formula-safe cells."""
    cols: list[str] = []
    for row in data:
        for k in row:
            if k not in cols:
                cols.append(k)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    for row in data:
        w.writerow([_cell(row.get(c)) for c in cols])
    return buf.getvalue()


# ==== deletion =========================================================================================

DELETION_STATUSES = ("pending", "cancelled", "executed")
_DEL_COLS = "id, status, requested_by, reason, requested_at, hold_until, cancelled_by, cancelled_at"


@dataclass(frozen=True)
class DeletionRequest:
    id: UUID
    status: str
    requested_by: UUID | None
    reason: str
    requested_at: datetime
    hold_until: datetime
    cancelled_by: UUID | None
    cancelled_at: datetime | None
    tenant_id: UUID | None = None


def _del(r, tenant_id: UUID | None = None) -> DeletionRequest:
    return DeletionRequest(id=r.id, status=r.status, requested_by=r.requested_by, reason=r.reason,
                           requested_at=r.requested_at, hold_until=r.hold_until, cancelled_by=r.cancelled_by,
                           cancelled_at=r.cancelled_at, tenant_id=tenant_id)


def request_deletion(s: TenantSession, *, reason: str, confirm_name: str) -> DeletionRequest:
    """Ask to delete the whole tenant. Owner/admin only; ``confirm_name`` must be the tenant's name.
    The hold is 7 days from now, set by the database. One pending request at a time (409)."""
    _require_admin(s)
    reason = (reason or "").strip()
    _check(0 < len(reason) <= MAX_REASON, "reason must be 1-500 characters")
    t = one_or_none(s, "select name from tenant where id = :t", t=s.tenant_id)
    if t is None:
        raise StoreNotFound("tenant not found", details={"table": "tenant", "id": str(s.tenant_id)})
    _check((confirm_name or "").strip() == t.name, "type the organization name exactly to confirm")
    sp = s.conn.begin_nested()
    try:
        r = one_or_none(s, f"""
            insert into deletion_request (id, tenant_id, requested_by, reason, hold_until)
            values (:i, :t, :u, :r, now() + :hold) returning {_DEL_COLS}""",
                        i=_uuid7(), t=s.tenant_id, u=s.user_id, r=reason, hold=DELETION_HOLD)
        sp.commit()
    except IntegrityError as e:
        sp.rollback()
        if "deletion_request_one_pending" in str(e.orig):
            raise StoreInvalidTransition("a deletion request is already pending", details={"status": "pending"}) from None
        raise
    return _del(r, s.tenant_id)


def cancel_deletion(s: TenantSession, request_id: UUID) -> DeletionRequest:
    _require_admin(s)
    cur = one_or_none(s, f"select {_DEL_COLS} from deletion_request where id = :i", i=request_id)
    if cur is None:
        raise StoreNotFound(f"deletion request {request_id} not found",
                            details={"table": "deletion_request", "id": str(request_id)})
    if cur.status != "pending":
        raise StoreInvalidTransition(f"deletion request is {cur.status}", details={"status": cur.status})
    r = one_or_none(s, f"""
        update deletion_request set status = 'cancelled', cancelled_by = :u, cancelled_at = now()
         where id = :i returning {_DEL_COLS}""", i=request_id, u=s.user_id)
    return _del(r, s.tenant_id)


def list_deletions(s: TenantSession, limit: int = 20) -> list[DeletionRequest]:
    _require_admin(s)
    return [_del(r, s.tenant_id) for r in rows(
        s, f"select {_DEL_COLS} from deletion_request order by id desc limit :n", n=max(1, min(limit, MAX_LIST)))]


def due_deletions(s: ServiceSession, now: datetime | None = None) -> list[DeletionRequest]:
    """Service role: pending requests whose 7-day hold is over."""
    now = now or datetime.now(timezone.utc)
    return [_del(r, r.tenant_id) for r in rows(s, f"""
        select tenant_id, {_DEL_COLS} from deletion_request where status = 'pending' and hold_until <= :now
         order by hold_until limit 100""", now=now)]


@dataclass(frozen=True)
class DeletionResult:
    log_id: UUID
    tenant_id: UUID
    tenant_name: str
    row_counts: dict[str, int]


def execute_deletion(s: ServiceSession, request_id: UUID, now: datetime | None = None) -> DeletionResult:
    """Service role, after the hold: write the proof of deletion, then delete the tenant (every tenant table
    cascades, the audit log included). Refuses a request that is not pending or still on hold."""
    now = now or datetime.now(timezone.utc)
    r = one_or_none(s, f"select tenant_id, {_DEL_COLS} from deletion_request where id = :i for update",
                    i=request_id)
    if r is None:
        raise StoreNotFound(f"deletion request {request_id} not found",
                            details={"table": "deletion_request", "id": str(request_id)})
    if r.status != "pending":
        raise StoreInvalidTransition(f"deletion request is {r.status}", details={"status": r.status})
    if now < r.hold_until:
        raise StoreInvalidTransition("the 7-day hold is not over", details={"hold_until": r.hold_until.isoformat()})
    t = one_or_none(s, "select name from tenant where id = :t", t=r.tenant_id)
    if t is None:
        raise StoreNotFound("tenant not found", details={"table": "tenant", "id": str(r.tenant_id)})
    # the request row reaches 'executed' first so the audit trigger records it, then everything goes
    one_or_none(s, "update deletion_request set status = 'executed' where id = :i returning id", i=request_id)
    log_id = _uuid7()
    counts = delete_tenant(s, r.tenant_id, confirm_name=t.name)
    one_or_none(s, """
        insert into tenant_deletion_log (id, deleted_tenant_id, tenant_name, deletion_request_id, requested_by,
                                         requested_at, row_counts)
        values (:i, :t, :n, :d, :u, :ra, cast(:c as jsonb)) returning id""",
                i=log_id, t=r.tenant_id, n=t.name[:200], d=request_id, u=r.requested_by, ra=r.requested_at,
                c=json.dumps(counts))
    return DeletionResult(log_id, r.tenant_id, t.name, counts)


def deletion_log(s: ServiceSession, tenant_id: UUID | str) -> list[dict[str, Any]]:
    """Service role: the proof-of-deletion rows for a tenant id (it outlives the tenant)."""
    return [dict(r._mapping) for r in rows(
        s, "select id, deleted_tenant_id as tenant_id, tenant_name, deletion_request_id, requested_by, requested_at, "
           "executed_at, row_counts from tenant_deletion_log where deleted_tenant_id = :t order by executed_at",
        t=UUID(str(tenant_id)))]


__all__ = [
    "DELETION_HOLD", "DELETION_STATUSES", "EXPORT_LINK_TTL", "EXPORT_STATUSES", "PROVIDERS", "PUBLIC_MAIL_DOMAINS",
    "DeletionRequest", "DeletionResult", "ExportRequest", "SsoConfig", "SsoDiscovery", "SsoPolicy",
    "cancel_deletion", "complete_export", "deletion_log", "delete_sso", "discover", "due_deletions", "email_domain",
    "execute_deletion", "export_for_download", "export_storage_ref", "fail_export", "get_export", "get_sso",
    "list_deletions", "list_exports", "normalize_domain", "put_sso", "request_deletion", "request_export",
    "sso_policy", "table_csv",
]
