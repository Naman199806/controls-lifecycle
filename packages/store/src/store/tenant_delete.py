"""Delete a company for real, and how long its data is kept (brief 303).

Deletion takes two people. An owner or admin asks (``store.tenant_admin.request_deletion``), a SECOND owner or admin
approves (:func:`approve`, which starts a 7-day hold; either may cancel during it), and only then can the service role
run :func:`execute`: the stored files go, every row of every tenant table goes (partitions through their parents, job
bookkeeping through its trigger), the database is checked for leftovers, and a signed certificate with the row counts
is written to ``tenant_deletion_log``, the only thing that stays. Migration 0303 enforces the second person in the
database. All of it is one transaction: if anything fails, no row is removed and the next run tries again.

Not reachable from here, and said so on every certificate: the buffer file on a plant PC, sign-in accounts at the
identity provider, and backups, which are not edited and age out.

Retention: readings (``store.timeseries``), audit log (``store.audit``, never under a year), photos (here).
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.exc import DBAPIError

from . import audit, tenant_admin
from ._sql import execute as run, one_or_none, rows
from .errors import StoreError, StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import ServiceSession, TenantSession
from .tenant_export import tenant_tables

PHOTO_DAYS_MIN, PHOTO_DAYS_MAX = 30, 3650

NOT_COVERED = (
    "Data a collector still holds on a plant PC (its buffer and state folder): the collector is deauthorised, but the "
    "server cannot reach that disk. Uninstall it and delete its state folder on each PC.",
    "Sign-in accounts at your identity provider: remove the application there.",
    "Our own sales records (for example a signed letter of intent), which are not part of your company's workspace.",
)

#: (tenant_id) -> number of files removed. Raises to abort the whole deletion.
RemoveFiles = Callable[[UUID], int]
#: canonical certificate bytes -> (signature, public key), both base64.
Signer = Callable[[bytes], tuple[str, str]]


def approve(s: TenantSession, request_id: UUID) -> tenant_admin.DeletionRequest:
    """The second person. Owner/admin, not the one who asked. The 7-day hold starts now (the database's clock)."""
    cur = next((d for d in tenant_admin.list_deletions(s, tenant_admin.MAX_LIST) if d.id == request_id), None)
    if cur is None:
        raise StoreNotFound(f"deletion request {request_id} not found",
                            details={"table": "deletion_request", "id": str(request_id)})
    if cur.status != "pending":
        raise StoreInvalidTransition(f"deletion request is {cur.status}", details={"status": cur.status})
    if cur.approved_at is not None:
        raise StoreInvalidTransition("this deletion is already approved", details={"status": "approved"})
    if cur.requested_by == s.user_id:
        raise StoreInvalidTransition("a second owner or admin must approve: you asked for this deletion",
                                     details={"reason": "same_person"})
    try:
        run(s, "update deletion_request set approved_by = :u, approved_at = now() where id = :i",
            u=s.user_id, i=request_id)
    except DBAPIError as e:                       # pragma: no cover - the database repeats the rules above
        raise StoreInvalidTransition("this deletion cannot be approved") from e
    return next(d for d in tenant_admin.list_deletions(s, tenant_admin.MAX_LIST) if d.id == request_id)


@dataclass(frozen=True)
class Due:
    id: UUID
    tenant_id: UUID


def due(s: ServiceSession, now: datetime | None = None) -> list[Due]:
    """Approved requests whose hold is over."""
    now = now or datetime.now(timezone.utc)
    return [Due(r.id, r.tenant_id) for r in rows(s, """
        select id, tenant_id from deletion_request
         where status = 'pending' and approved_at is not null and hold_until <= :now
         order by hold_until limit 100""", now=now)]


def row_counts(s: ServiceSession, tenant_id: UUID) -> dict[str, int]:
    """Rows of this company per table (tables with none are left out)."""
    out: dict[str, int] = {}
    for table, column in {"tenant": "id", **tenant_tables(s.conn)}.items():
        key = str(tenant_id) if column == "tenant" else tenant_id         # job tables keep the id as text
        n = int(one_or_none(s, f'select count(*) as n from "{table}" where "{column}" = :t', t=key).n)
        if n:
            out[table] = n
    return out


def canonical(certificate: dict[str, Any]) -> bytes:
    """The bytes that are signed and verified."""
    return json.dumps(certificate, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


@dataclass(frozen=True)
class Deletion:
    certificate: dict[str, Any]
    signature: str
    public_key: str


def execute(s: ServiceSession, request_id: UUID, *, remove_files: RemoveFiles, sign: Signer, backup_days: int,
            now: datetime | None = None) -> Deletion:
    """Delete the company of an approved, due request. Service role; the caller commits the transaction."""
    now = now or datetime.now(timezone.utc)
    r = one_or_none(s, "select * from deletion_request where id = :i for update", i=request_id)
    if r is None:
        raise StoreNotFound(f"deletion request {request_id} not found",
                            details={"table": "deletion_request", "id": str(request_id)})
    if r.status != "pending":
        raise StoreInvalidTransition(f"deletion request is {r.status}", details={"status": r.status})
    if r.approved_at is None:
        raise StoreInvalidTransition("a second owner or admin has not approved this deletion")
    if now < r.hold_until:
        raise StoreInvalidTransition("the 7-day hold is not over", details={"hold_until": r.hold_until.isoformat()})
    tid = r.tenant_id
    name = one_or_none(s, "select name from tenant where id = :t", t=tid).name
    counts = row_counts(s, tid)
    keys = one_or_none(s, "select count(*) as n from api_key where tenant_id = :t and revoked_at is null", t=tid).n
    files_removed = remove_files(tid)
    # 'executed' first so the audit trigger records it, then everything goes
    run(s, "update deletion_request set status = 'executed' where id = :i", i=request_id)
    run(s, "delete from tenant where id = :t", t=tid)
    for table in row_counts(s, tid):                     # anything the cascade did not reach
        column = tenant_tables(s.conn)[table]
        run(s, f'delete from "{table}" where "{column}" = :t', t=str(tid) if column == "tenant" else tid)
    if left := row_counts(s, tid):
        raise StoreError("rows are left after the delete; nothing was removed", details={"left": left})
    log_id = audit._uuid7()
    certificate = {
        "certificate": "company-deletion", "version": 1, "id": str(log_id), "tenant_id": str(tid), "tenant_name": name,
        "request_id": str(request_id), "requested_by": str(r.requested_by) if r.requested_by else None,
        "requested_at": r.requested_at.isoformat(),
        "approved_by": str(r.approved_by) if r.approved_by else None, "approved_at": r.approved_at.isoformat(),
        "hold_until": r.hold_until.isoformat(), "executed_at": now.isoformat(),
        "row_counts": counts, "total_rows": sum(counts.values()), "rows_left": 0, "files_removed": files_removed,
        "collector_keys_deauthorised": int(keys), "not_covered": list(NOT_COVERED),
        "backups": {"retention_days": backup_days, "last_expires_on": (now + timedelta(days=backup_days)).date().isoformat(),
                    "note": "Backups are not edited. They age out on this date; a restore from one of them must "
                            "repeat this deletion before the system is used."},
    }
    signature, public_key = sign(canonical(certificate))
    run(s, """
        insert into tenant_deletion_log (id, deleted_tenant_id, tenant_name, deletion_request_id, requested_by,
                                         requested_at, approved_by, approved_at, row_counts, files_removed,
                                         certificate, signature, public_key)
        values (:i, :t, :n, :d, :u, :ra, :ab, :aa, cast(:c as jsonb), :f, cast(:cert as jsonb), :sig, :pk)""",
        i=log_id, t=tid, n=name[:200], d=request_id, u=r.requested_by, ra=r.requested_at, ab=r.approved_by,
        aa=r.approved_at, c=json.dumps(counts), f=files_removed, cert=json.dumps(certificate), sig=signature,
        pk=public_key)
    return Deletion(certificate, signature, public_key)


# ==== retention ========================================================================================

@dataclass(frozen=True)
class RecordRetention:
    audit_days: int
    photo_days: int | None


def get_record_retention(s: TenantSession) -> RecordRetention:
    return RecordRetention(audit.get_settings(s).audit_retention_days, get_photo_days(s, s.tenant_id))


def put_record_retention(s: TenantSession, *, audit_days: int, photo_days: int | None) -> RecordRetention:
    """Owner/admin only. The audit log is never kept under a year (``store.audit``)."""
    tenant_admin._require_admin(s)
    audit.put_settings(s, audit_retention_days=audit_days)
    put_photo_days(s, photo_days)
    return get_record_retention(s)


def record_lines(r: RecordRetention) -> list[dict[str, str]]:
    """Plain words for the trust page, in the shape of ``store.timeseries.trust_summary``."""
    years = r.audit_days / 365
    return [
        {"data": "Photos", "kept": "kept" if r.photo_days is None else f"{r.photo_days} days",
         "detail": "Floor, stop, round and ticket photos. Kept until you set a limit, delete them or leave."},
        {"data": "Audit log", "kept": f"{r.audit_days} days" + (f" (about {years:.0f} years)" if years >= 2 else ""),
         "detail": "Who did what and when. Never less than one year."},
    ]

def get_photo_days(s: TenantSession | ServiceSession, tenant_id: UUID) -> int | None:
    r = one_or_none(s, "select photo_retention_days from compliance_setting where tenant_id = :t", t=tenant_id)
    return r.photo_retention_days if r is not None else None


def put_photo_days(s: TenantSession, days: int | None) -> int | None:
    """``None`` keeps photos until the company deletes them or leaves. Call :func:`put_record_retention`."""
    if days is not None and not PHOTO_DAYS_MIN <= days <= PHOTO_DAYS_MAX:
        raise StoreInvalidInput(f"photo_days must be between {PHOTO_DAYS_MIN} and {PHOTO_DAYS_MAX}",
                                details={"field": "photo_days"})
    run(s, """
        insert into compliance_setting (tenant_id, photo_retention_days, updated_by, updated_at)
        values (:t, :d, :u, now())
        on conflict (tenant_id) do update
           set photo_retention_days = excluded.photo_retention_days, updated_by = excluded.updated_by,
               updated_at = now()""", t=s.tenant_id, d=days, u=s.user_id)
    return days


def retention_targets(s: ServiceSession) -> list[UUID]:
    return [r.id for r in rows(s, "select id from tenant order by id")]


def expired_photos(s: ServiceSession, tenant_id: UUID, now: datetime | None = None) -> list[str]:
    """Stored refs of photos older than the company's setting. Ticket photos are also hidden (their normal delete);
    floor, stop and round records stay and only their picture goes."""
    days = get_photo_days(s, tenant_id)
    if days is None:
        return []
    before = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    refs = [r.ref for r in rows(s, """
        select photo_ref as ref from floor_log where tenant_id = :t and photo_ref is not null and created_at < :b
        union select photo_ref from stop_reason where tenant_id = :t and photo_ref is not null and created_at < :b
        union select photo_ref from round_finding where tenant_id = :t and photo_ref is not null and found_at < :b""",
        t=tenant_id, b=before)]
    for r in rows(s, """
        update ticket_attachment set hidden_at = coalesce(hidden_at, now()), hidden_by_name = coalesce(hidden_by_name,
               'retention') where tenant_id = :t and mime like 'image/%' and created_at < :b
        returning storage_key, preview_key""", t=tenant_id, b=before):
        refs += [k for k in (r.storage_key, r.preview_key) if k]
    return refs


__all__ = ["NOT_COVERED", "PHOTO_DAYS_MAX", "PHOTO_DAYS_MIN", "Deletion", "Due", "RecordRetention", "approve",
           "canonical", "due", "execute", "expired_photos", "get_photo_days", "get_record_retention", "put_photo_days",
           "put_record_retention", "record_lines", "retention_targets", "row_counts"]
