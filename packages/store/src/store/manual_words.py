"""A manual's words, worked out once (brief 356, db/migrations/0356). This module keeps them; it does not read them.

Reads run under the company's RLS. ``backlog`` is for the worker's background job and lists ids only.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional, Sequence
from uuid import UUID

from sqlalchemy import text

from ._sql import rows
from .errors import StoreNotFound
from .session import ServiceSession, TenantSession

RETRY_HOURS = 24           # a file that could not be read is tried again after this


@dataclass(frozen=True)
class Waiting:
    tenant_id: UUID
    document_id: UUID
    storage_ref: str


def save(s: TenantSession | ServiceSession, document_id: UUID, version: str, pages: Optional[list[Any]]) -> None:
    """Keep ``pages`` for the document, replacing what was there; None records a file that could not be read. The
    company is the document's own."""
    done = s.conn.execute(text(
        "insert into manual_words (document_id, tenant_id, version, pages) "
        "select d.id, d.tenant_id, :v, cast(:p as jsonb) from document d where d.id = :d "
        "on conflict (document_id) do update set version = excluded.version, pages = excluded.pages, "
        "tried_at = now()"),
        {"d": document_id, "v": version,
         "p": None if pages is None else json.dumps(pages, ensure_ascii=False, separators=(",", ":"))})
    if not done.rowcount:
        raise StoreNotFound(f"document {document_id} not found", details={"table": "document", "id": str(document_id)})


def load(s: TenantSession, document_ids: Sequence[UUID], version: str) -> dict[UUID, list[Any]]:
    """The stored pages of those documents that have them in this version."""
    if not document_ids:
        return {}
    got = rows(s, "select document_id, pages from manual_words where document_id = any(:d) and version = :v "
                  "and pages is not null", d=list(document_ids), v=version)
    return {r.document_id: r.pages for r in got}


def backlog(s: ServiceSession, version: str, limit: int) -> list[Waiting]:
    """Manuals of any company that still need their words, never tried ones first, then the newest."""
    got = s.conn.execute(text(
        "select d.tenant_id, d.id, d.storage_path from document d "
        "left join manual_words w on w.document_id = d.id "
        "where d.id in (select document_id from machine_manual union "
        "               select source_document_id from extraction where source_kind = 'manual_pdf') "
        "and (w.document_id is null or (w.version <> :v) "
        "     or (w.pages is null and w.tried_at < now() - make_interval(hours => :h))) "
        "order by (w.document_id is not null), d.created_at desc, d.id limit :n"),
        {"v": version, "h": RETRY_HOURS, "n": max(1, min(limit, 500))})
    return [Waiting(r.tenant_id, r.id, r.storage_path) for r in got]


__all__ = ["RETRY_HOURS", "Waiting", "backlog", "load", "save"]
