"""Spare parts read from OEM manuals, per machine (brief 66). Reads over existing tables only.

A manual's part rows are ``extraction`` proposals (source_kind ``manual_pdf``, target_table
``machine_spare_part``) whose payload names the machine. A confirmed row points at the shared
``catalog_part`` (target_id); the machine's spare-parts list is its confirmed rows. No new table:
see the PR's integration notes for a later ``machine_spare_part`` table and payload index.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Optional
from uuid import UUID

from ._sql import paged_by_id, require_visible, rows
from .errors import StoreInvalidInput
from .extractions import _evidence_for, _map
from .models import Extraction
from .pagination import Page
from .session import TenantSession

SOURCE_KIND = "manual_pdf"
TARGET_TABLE = "machine_spare_part"
STATUSES = ("proposed", "confirmed", "rejected")

_X = ("x.id, x.source_kind, x.source_document_id, x.target_table, x.target_id, x.payload, x.confidence, "
      "x.model, x.status, x.reviewed_by, x.reviewed_at, x.created_at, x.review_reason")
_SELECT = (f"select * from (select {_X}, m.name as catalog_manufacturer, cp.catalog_number as catalog_base, "
           "cp.series as catalog_series from extraction x "
           "left join catalog_part cp on x.status = 'confirmed' and cp.id = x.target_id "
           "left join manufacturer m on m.id = cp.manufacturer_id "
           f"where x.source_kind = '{SOURCE_KIND}' and x.target_table = '{TARGET_TABLE}' "
           "and x.payload->>'machine_id' = :m) q")


@dataclass(frozen=True)
class ManualPart:
    extraction: Extraction
    catalog_manufacturer: Optional[str]   # confirmed rows: the catalog part's manufacturer (full name)
    catalog_number: Optional[str]         # confirmed rows: normalized base
    catalog_series: Optional[str]


@dataclass(frozen=True)
class ManualSummary:
    document_id: UUID
    filename: Optional[str]
    size_bytes: Optional[int]
    created_at: datetime
    proposed: int
    confirmed: int
    rejected: int


def _part(r) -> ManualPart:
    return ManualPart(extraction=_map(r), catalog_manufacturer=r.catalog_manufacturer,
                      catalog_number=r.catalog_base, catalog_series=r.catalog_series)


def list_for_machine(s: TenantSession, machine_id: UUID, *, status: Optional[str] = None,
                     document_id: Optional[UUID] = None, cursor: Optional[str] = None,
                     limit: Optional[int] = None) -> Page[ManualPart]:
    """Part rows of a machine's manuals, oldest first, with their evidence."""
    if status is not None and status not in STATUSES:
        raise StoreInvalidInput(f"unknown status {status!r}", details={"allowed": list(STATUSES)})
    require_visible(s, "machine", machine_id)
    where, params = [], {"m": str(machine_id)}
    if status:
        where.append("status = :st")
        params["st"] = status
    if document_id:
        where.append("source_document_id = :doc")
        params["doc"] = document_id
    page = paged_by_id(s, "manual_parts", _SELECT, where, params, cursor, limit, _part)
    ev = _evidence_for(s, [p.extraction.id for p in page.items])
    return Page(items=[replace(p, extraction=replace(p.extraction, evidence=ev[p.extraction.id]))
                       for p in page.items], next_cursor=page.next_cursor)


def list_manuals(s: TenantSession, machine_id: UUID, limit: int = 100) -> list[ManualSummary]:
    """Manuals uploaded for the machine (or that gave it part rows), newest first, with part-row counts."""
    require_visible(s, "machine", machine_id)
    got = rows(
        s,
        "select d.id, d.filename, d.size_bytes, d.created_at, "
        "count(x.id) filter (where x.status = 'proposed') as proposed, "
        "count(x.id) filter (where x.status = 'confirmed') as confirmed, "
        "count(x.id) filter (where x.status = 'rejected') as rejected "
        "from document d left join extraction x on x.source_document_id = d.id "
        f"and x.source_kind = '{SOURCE_KIND}' and x.target_table = '{TARGET_TABLE}' and x.payload->>'machine_id' = :m "
        "where d.id in (select source_document_id from extraction "
        f"where source_kind = '{SOURCE_KIND}' and target_table = '{TARGET_TABLE}' and payload->>'machine_id' = :m "
        "union select document_id from machine_manual where machine_id = cast(:m as uuid)) "
        "group by d.id order by d.created_at desc, d.id limit :lim",
        m=str(machine_id), lim=max(1, min(limit, 500)))
    return [ManualSummary(document_id=r.id, filename=r.filename, size_bytes=r.size_bytes,
                          created_at=r.created_at, proposed=r.proposed, confirmed=r.confirmed,
                          rejected=r.rejected) for r in got]


def existing_keys(s: TenantSession, machine_id: UUID, document_id: UUID) -> set[tuple[str, Optional[str], int]]:
    """(catalog_number, series, page) already read from this manual for this machine, whatever a person
    decided (a rejected row stays rejected), so re-reading the same file never queues a row twice."""
    got = rows(
        s,
        "select payload->>'catalog_number' as c, payload->>'series' as ser, payload->>'page' as p "
        f"from extraction where source_kind = '{SOURCE_KIND}' and target_table = '{TARGET_TABLE}' "
        "and source_document_id = :doc and payload->>'machine_id' = :m",
        doc=document_id, m=str(machine_id))
    return {(r.c, r.ser, int(r.p)) for r in got if r.c and r.p and r.p.isdigit()}


__all__ = ["ManualPart", "ManualSummary", "SOURCE_KIND", "STATUSES", "TARGET_TABLE", "existing_keys",
           "list_for_machine", "list_manuals"]
