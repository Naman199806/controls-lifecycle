"""Document repository: one row per uploaded file, deduplicated per tenant by content hash.

The bytes live in object storage (``jobqueue`` DocumentStore); this table holds the reference
(``storage_ref``, column ``storage_path``) and what we know about the file. Devices and
extractions point back here through ``source_document_id``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from ._sql import one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page
from .session import TenantSession

# Must match the CHECK constraint on document.kind (latest: db/migrations/0018). A test keeps them in sync.
KINDS = ("l5x", "aml", "gxworks_csv", "storeroom", "cmms", "mes", "photo", "manual", "other",
         "fanuc_ls", "abb_rapid", "robot_alarm_csv")
# Robot exports are attached to their machine with a parsed summary (document.machine_id / metadata).
ROBOT_KINDS = ("fanuc_ls", "abb_rapid", "robot_alarm_csv")
MAX_METADATA_BYTES = 8 * 1024 * 1024      # same as the CHECK on document.metadata
MAX_MACHINE_DOCUMENTS = 200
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


# --- documents attached to a machine (robot programs, summaries, alarm logs; migration 0018) ----------

@dataclass(frozen=True)
class MachineDocument:
    id: UUID
    kind: str
    filename: str | None
    created_at: datetime
    metadata: dict


def attach_to_machine(s: TenantSession, document_id: UUID, machine_id: UUID, metadata: dict) -> None:
    """Attach a parsed document to its machine and store its summary JSON (replaces earlier metadata)."""
    if not isinstance(metadata, dict):
        raise StoreInvalidInput("metadata must be a JSON object", details={"field": "metadata"})
    payload = json.dumps(metadata, separators=(",", ":"), default=str)
    if len(payload.encode("utf-8")) > MAX_METADATA_BYTES:
        raise StoreInvalidInput("metadata is too large", details={"field": "metadata",
                                                                   "limit": MAX_METADATA_BYTES})
    require_visible(s, "machine", machine_id)
    r = one_or_none(s, "update document set machine_id = :m, metadata = cast(:meta as jsonb) "
                       "where id = :id returning id", m=machine_id, meta=payload, id=document_id)
    if r is None:
        raise StoreNotFound(f"document {document_id} not found",
                            details={"table": "document", "id": str(document_id)})


def list_for_machine(s: TenantSession, machine_id: UUID, kinds: tuple[str, ...] = ROBOT_KINDS,
                     limit: int = MAX_MACHINE_DOCUMENTS) -> list[MachineDocument]:
    """Documents attached to a machine, newest first, bounded by ``limit`` (max 200)."""
    bad = [k for k in kinds if k not in KINDS]
    if bad or not kinds:
        raise StoreInvalidInput("unknown document kind", details={"field": "kinds", "kinds": bad})
    require_visible(s, "machine", machine_id)
    n = max(1, min(int(limit), MAX_MACHINE_DOCUMENTS))
    found = rows(s, "select id, kind, filename, created_at, metadata from document "
                    "where machine_id = :m and kind = any(:kinds) "
                    "order by created_at desc, id desc limit :n", m=machine_id, kinds=list(kinds), n=n)
    return [MachineDocument(id=r.id, kind=r.kind, filename=r.filename, created_at=r.created_at,
                            metadata=dict(r.metadata or {})) for r in found]
