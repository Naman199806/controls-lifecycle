"""Fault-code library (brief 73): alarm / fault rows read from OEM manuals, per machine and model.

Proposals are ``extraction`` rows (source_kind ``manual_pdf``, target_table ``fault_code``) whose
payload names the machine; a person confirms one with ``confirm``, which writes the ``fault_code``
row (with the page and quoted line) and marks the extraction confirmed in the same transaction.
``lookup`` serves the assistant: confirmed rows of the machine, plus rows of other machines of the
same oem + model. Read-only toward plant systems.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .extractions import _evidence_for, _map
from .extractions import confirm as _confirm_extraction
from .extractions import get as _get_extraction
from .models import Extraction
from .pagination import Page
from .session import TenantSession

SOURCE_KIND = "manual_pdf"
TARGET_TABLE = "fault_code"
STATUSES = ("proposed", "confirmed", "rejected")
MAX_LOOKUP = 50
MAX_LIBRARY = 2000

_COLS = ("id, machine_id, oem, model, code, code_key, meaning, causes, remedy, source_document_id, page, line, "
         "quote, origin, extraction_id, confirmed_by, created_at")
_X = ("id, source_kind, source_document_id, target_table, target_id, payload, confidence, model, status, "
      "reviewed_by, reviewed_at, created_at, review_reason")
_PROPOSALS = (f"select {_X} from extraction where source_kind = '{SOURCE_KIND}' "
              f"and target_table = '{TARGET_TABLE}' and payload->>'machine_id' = :m")


@dataclass(frozen=True)
class FaultCode:
    id: UUID
    machine_id: Optional[UUID]
    oem: Optional[str]
    model: Optional[str]
    code: str
    code_key: str
    meaning: Optional[str]
    causes: tuple[str, ...]
    remedy: Optional[str]
    source_document_id: Optional[UUID]
    page: int
    line: Optional[int]
    quote: str
    origin: str
    extraction_id: Optional[UUID]
    confirmed_by: Optional[UUID]
    created_at: datetime
    document_filename: Optional[str] = None


def _row(r) -> FaultCode:
    return FaultCode(id=r.id, machine_id=r.machine_id, oem=r.oem, model=r.model, code=r.code, code_key=r.code_key,
                     meaning=r.meaning, causes=tuple(r.causes or ()), remedy=r.remedy,
                     source_document_id=r.source_document_id, page=r.page, line=r.line, quote=r.quote,
                     origin=r.origin, extraction_id=r.extraction_id, confirmed_by=r.confirmed_by,
                     created_at=r.created_at, document_filename=getattr(r, "filename", None))


def _key(code: str) -> str:
    from parser.documents.fault_codes import normalize_fault_code

    return normalize_fault_code(code)


# ---- proposals (review queue) --------------------------------------------------------------

def list_proposals(s: TenantSession, machine_id: UUID, *, status: Optional[str] = None,
                   document_id: Optional[UUID] = None, cursor: Optional[str] = None,
                   limit: Optional[int] = None) -> Page[Extraction]:
    """Fault-code proposals of a machine's manuals, with their evidence."""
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
    page = paged_by_id(s, "fault_code_proposals", f"select * from ({_PROPOSALS}) q", where, params, cursor, limit,
                       _map)
    ev = _evidence_for(s, [x.id for x in page.items])
    return Page(items=[replace(x, evidence=ev[x.id]) for x in page.items], next_cursor=page.next_cursor)


def existing_keys(s: TenantSession, machine_id: UUID, document_id: UUID) -> set[tuple[str, int]]:
    """(code_key, page) already proposed from this manual for this machine, whatever was decided."""
    got = rows(s, f"select payload->>'code_key' as k, payload->>'page' as p from ({_PROPOSALS}) q "
                  "where source_document_id = :doc", m=str(machine_id), doc=document_id)
    return {(r.k, int(r.p)) for r in got if r.k and r.p and r.p.isdigit()}


def _quote(x: Extraction) -> tuple[Optional[int], Optional[str]]:
    for e in x.evidence or []:
        if e.kind == "text_span" and e.excerpt:
            line = (e.locator or {}).get("line")
            return (line if isinstance(line, int) else None), e.excerpt
    return None, None


def confirm(s: TenantSession, extraction_id: UUID, reviewer: UUID) -> FaultCode:
    """A person accepts a proposal: write the fault_code row and mark the extraction confirmed, together.
    Raises StoreNotFound for a row that is not a fault-code proposal, StoreInvalidTransition when it is
    no longer proposed or lacks its code, page or quote."""
    x = _get_extraction(s, extraction_id)
    if (x.source_kind, x.target_table) != (SOURCE_KIND, TARGET_TABLE):
        raise StoreNotFound(f"fault code proposal {extraction_id} not found",
                            details={"table": "extraction", "id": str(extraction_id)})
    if x.status != "proposed":
        raise StoreInvalidTransition(f"proposal is {x.status}, not proposed",
                                     details={"id": str(x.id), "from": x.status, "to": "confirmed"})
    pl: dict[str, Any] = dict(x.payload or {})
    line, quote = _quote(x)
    code = str(pl.get("code") or "").strip()
    page = pl.get("page")
    causes = [str(c)[:1000] for c in (pl.get("causes") or []) if str(c).strip()][:20]
    if not code or not isinstance(page, int) or page < 1 or not quote or not (
            pl.get("meaning") or pl.get("remedy") or causes):
        raise StoreInvalidTransition("proposal lacks its code, page, quoted line or text",
                                     details={"id": str(x.id), "to": "confirmed"})
    machine_id = UUID(str(pl["machine_id"]))
    m = one_or_none(s, "select oem, model from machine where id = :id", id=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    r = one_or_none(
        s,
        f"insert into fault_code (tenant_id, machine_id, oem, model, code, code_key, meaning, causes, remedy, "
        f"source_document_id, page, line, quote, origin, extraction_id, confirmed_by) values (:t, :m, :oem, :model, "
        f":code, :key, :meaning, :causes, :remedy, :doc, :page, :line, :quote, :origin, :x, :u) returning {_COLS}",
        t=s.tenant_id, m=machine_id, oem=(m.oem or None), model=(m.model or None), code=code[:40], key=_key(code),
        meaning=(str(pl["meaning"])[:1000] if pl.get("meaning") else None), causes=causes,
        remedy=(str(pl["remedy"])[:2000] if pl.get("remedy") else None), doc=x.source_document_id, page=page,
        line=line, quote=quote[:4000], origin=pl.get("origin") if pl.get("origin") in ("ai", "hand") else "rule", x=x.id, u=reviewer)
    _confirm_extraction(s, x.id, reviewer, target_id=r.id)
    return _row(r)


# ---- the library ---------------------------------------------------------------------------

_LIB = (f"select f.{_COLS.replace(', ', ', f.')}, d.filename from fault_code f "
        "left join document d on d.id = f.source_document_id ")
_SCOPE = ("(f.machine_id = :m or (f.model is not null and lower(f.model) = lower(:model) "
          "and lower(coalesce(f.oem, '')) = lower(coalesce(:oem, ''))))")


def _machine(s: TenantSession, machine_id: UUID):
    m = one_or_none(s, "select id, oem, model from machine where id = :id", id=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return m


def lookup(s: TenantSession, machine_id: UUID, code: str) -> list[FaultCode]:
    """Confirmed rows for ``code`` (any spelling: 'E-101' == 'e101') on this machine or its model."""
    m = _machine(s, machine_id)
    key = _key(code)
    if not key:
        return []
    got = rows(s, _LIB + f"where f.code_key = :k and {_SCOPE} order by (f.machine_id = :m) desc nulls last, "
                          "f.created_at, f.id limit :n",
               k=key, m=machine_id, model=m.model or None, oem=m.oem or None, n=MAX_LOOKUP)
    return [_row(r) for r in got]


def list_for_machine(s: TenantSession, machine_id: UUID, limit: int = MAX_LIBRARY) -> list[FaultCode]:
    """The machine's fault-code library (its own rows and its model's), by code. Bounded."""
    m = _machine(s, machine_id)
    got = rows(s, _LIB + f"where {_SCOPE} order by f.code_key, f.created_at, f.id limit :n",
               m=machine_id, model=m.model or None, oem=m.oem or None, n=max(1, min(limit, MAX_LIBRARY)))
    return [_row(r) for r in got]


@dataclass(frozen=True)
class MachineManual:
    document_id: UUID
    filename: Optional[str]
    storage_ref: str
    created_at: datetime


def machine_manuals(s: TenantSession, machine_id: UUID, limit: int = 5) -> list[MachineManual]:
    """Manuals read for this machine, newest first. Bounded: the assistant searches their page text. A manual that
    gave no part or fault-code row is one too (``machine_manual``, brief 332): its words can still answer."""
    require_visible(s, "machine", machine_id)
    got = rows(s, "select d.id, d.filename, d.storage_path, d.created_at from document d where d.id in ("
                  f"select x.source_document_id from extraction x where x.source_kind = '{SOURCE_KIND}' "
                  "and x.payload->>'machine_id' = :m union select mm.document_id from machine_manual mm "
                  "where mm.machine_id = :id) order by d.created_at desc, d.id limit :n",
               m=str(machine_id), id=machine_id, n=max(1, min(limit, 20)))
    return [MachineManual(r.id, r.filename, r.storage_path, r.created_at) for r in got]


__all__ = ["FaultCode", "MAX_LIBRARY", "MAX_LOOKUP", "MachineManual", "SOURCE_KIND", "STATUSES", "TARGET_TABLE",
           "confirm", "existing_keys", "list_for_machine", "list_proposals", "lookup", "machine_manuals"]
