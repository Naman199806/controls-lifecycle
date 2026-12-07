"""Document repository: one row per uploaded file, deduplicated per tenant by content hash.

The bytes live in object storage (``jobqueue`` DocumentStore); this table holds the reference
(``storage_ref``, column ``storage_path``) and what we know about the file. Devices and
extractions point back here through ``source_document_id``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from ._sql import one_or_none, paged_by_id, require_visible
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page
from .session import TenantSession

KINDS = ("l5x", "aml", "gxworks_csv", "storeroom", "cmms", "mes", "photo", "manual", "other")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

_COLS = "id, kind, filename, sha256, size_bytes, storage_path, status, uploaded_by, created_at"
_SELECT = f"select {_COLS} from document"

_INSERT = f"""
insert into document (tenant_id, kind, filename, sha256, size_bytes, storage_path, uploaded_by)
values (:t, :kind, :fn, :sha, :size, :ref, :by)
on conflict (tenant_id, sha256) where sha256 is not null do nothing
returning {_COLS}
"""


@dataclass(frozen=True)
class Document:
    id: UUID
    kind: str
    filename: str | None
    sha256: str | None
    size_bytes: int | None
    storage_ref: str
    status: str
    uploaded_by: UUID | None
    created_at: datetime


def _map(r) -> Document:
    return Document(id=r.id, kind=r.kind, filename=r.filename, sha256=r.sha256,
                    size_bytes=r.size_bytes, storage_ref=r.storage_path, status=r.status,
                    uploaded_by=r.uploaded_by, created_at=r.created_at)


def _validate(kind: str, sha256: str, size_bytes: int, storage_ref: str) -> str:
    if kind not in KINDS:
        raise StoreInvalidInput(f"unknown document kind {kind!r}", details={"field": "kind"})
    sha = (sha256 or "").lower()
    if not _SHA256.match(sha):
        raise StoreInvalidInput("sha256 must be 64 hex characters", details={"field": "sha256"})
    if size_bytes is None or size_bytes < 0:
        raise StoreInvalidInput("size_bytes must be >= 0", details={"field": "size_bytes"})
    if not storage_ref:
        raise StoreInvalidInput("storage_ref is required", details={"field": "storage_ref"})
    return sha


def create(s: TenantSession, kind: str, filename: str, sha256: str, size_bytes: int,
           storage_ref: str, uploaded_by: UUID | str | None = None) -> Document:
    """Record an uploaded file. Same (tenant, sha256) returns the existing row unchanged."""
    sha = _validate(kind, sha256, size_bytes, storage_ref)
    by = UUID(str(uploaded_by)) if uploaded_by is not None else s.user_id
    r = one_or_none(s, _INSERT, t=s.tenant_id, kind=kind, fn=filename, sha=sha, size=size_bytes,
                    ref=storage_ref, by=by)
    if r is not None:
        return _map(r)
    # Conflict: the row exists. RLS scopes this lookup to the caller's tenant.
    existing = get_by_sha256(s, sha)
    if existing is None:  # pragma: no cover - only if the row vanished between statements
        raise StoreNotFound("document not found after dedupe", details={"table": "document"})
    return existing


def get(s: TenantSession, document_id: UUID) -> Document:
    r = one_or_none(s, _SELECT + " where id = :id", id=document_id)
    if r is None:
        raise StoreNotFound(f"document {document_id} not found",
                            details={"table": "document", "id": str(document_id)})
    return _map(r)


def get_by_sha256(s: TenantSession, sha256: str) -> Document | None:
    r = one_or_none(s, _SELECT + " where sha256 = :sha", sha=(sha256 or "").lower())
    return _map(r) if r is not None else None


def list_by_machine(s: TenantSession, machine_id: UUID, cursor: str | None = None,
                    limit: int | None = None) -> Page[Document]:
    """Documents that sourced at least one device on the machine."""
    require_visible(s, "machine", machine_id)
    where = ["id in (select source_document_id from device where machine_id = :m)"]
    return paged_by_id(s, "document", _SELECT, where, {"m": machine_id}, cursor, limit, _map)


def list_by_plant(s: TenantSession, plant_id: UUID, cursor: str | None = None,
                  limit: int | None = None) -> Page[Document]:
    """Documents that sourced devices on any machine of the plant."""
    require_visible(s, "plant", plant_id)
    where = ["id in (select d.source_document_id from device d "
             "join machine m on m.id = d.machine_id join line l on l.id = m.line_id "
             "where l.plant_id = :p)"]
    return paged_by_id(s, "document", _SELECT, where, {"p": plant_id}, cursor, limit, _map)
