"""OEM manuals and spare-parts lists for a machine (brief 66).

POST /machines/{id}/manuals                              upload a PDF -> 202 + job (extract_manual_parts)
GET  /machines/{id}/manuals                              manuals read for the machine, with row counts
GET  /machines/{id}/manuals/{document_id}/pages/{n}      one page's extracted text (evidence viewer)
GET  /machines/{id}/manual-parts                         part rows (proposed / confirmed / rejected)
POST /machines/{id}/manual-parts/{extraction_id}/confirm a person accepts a row -> machine spare-parts list
POST /machines/{id}/manual-parts/{extraction_id}/reject  a person rejects a row, with a reason

Rows read by the parts-table rules and rows the AI proposed both wait in the review queue. Confirm is a
person's action behind deterministic checks (quote on file, valid part number, manufacturer named); it
records the catalog part, never compatibility. Read-only toward plant systems.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import PurePath
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import db
from ..db import tenant_db
from ..deps import read_upload, require
from .jobs import JobAccepted, _accept, _idem, _store_document

router = APIRouter(tags=["manuals"])

JOB_KIND = "extract_manual_parts"
MANUAL_MAX_BYTES = 25 * 1024 * 1024
SOURCE_KIND = "manual_pdf"
TARGET_TABLE = "machine_spare_part"
AI_LABEL = "AI suggestion · needs review"
RULE_LABEL = "Read from parts table · needs review"

Origin = Literal["rule", "ai"]
Status = Literal["proposed", "confirmed", "rejected"]


# ---- schemas ------------------------------------------------------------------------------

class ManualOut(BaseModel):
    document_id: UUID
    filename: Optional[str]
    size_bytes: Optional[int]
    created_at: datetime
    proposed: int
    confirmed: int
    rejected: int


class ManualListOut(BaseModel):
    items: list[ManualOut]


class ManualPartOut(BaseModel):
    id: UUID
    status: str
    origin: Origin = Field(description="rule: read from a parts table by fixed rules; ai: proposed by the AI")
    label: str = Field(description="Trust label to show next to the row")
    part_number: str = Field(description="As printed in the manual")
    catalog_number: Optional[str] = Field(description="Normalized base (catalog part once confirmed)")
    series: Optional[str]
    description: Optional[str]
    quantity: Optional[int]
    manufacturer: Optional[str] = Field(description="Full vendor name, when the manual or the reviewer named it")
    document_id: Optional[UUID]
    page: int = Field(description="1-based page of the manual")
    line: Optional[int] = Field(description="1-based line on that page")
    quote: Optional[str] = Field(description="The exact line of the manual this row came from")
    confidence: float
    model: Optional[str]
    catalog_part_id: Optional[UUID] = Field(description="Set when confirmed")
    reviewed_at: Optional[datetime] = None
    review_reason: Optional[str] = None
    created_at: Optional[datetime] = None


class ManualPartPage(BaseModel):
    items: list[ManualPartOut]
    next_cursor: Optional[str] = None


class ManualPageOut(BaseModel):
    document_id: UUID
    page: int
    page_count: int
    lines: list[str]


class ConfirmManualPartIn(BaseModel):
    manufacturer: Optional[str] = Field(default=None, max_length=120,
                                        description="Required when the manual does not name the manufacturer")


class RejectManualPartIn(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


# ---- mapping and checks (pure: unit-tested without a database) ----------------------------

def _quote(x: Any) -> tuple[Optional[int], Optional[str]]:
    for e in x.evidence or []:
        if e.kind == "text_span" and e.excerpt:
            line = (e.locator or {}).get("line")
            return (line if isinstance(line, int) else None), e.excerpt
    return None, None


def part_out(p: Any) -> ManualPartOut:
    """``p`` is a store.manual_parts.ManualPart (or anything with .extraction and catalog fields)."""
    x = p.extraction
    pl = dict(x.payload or {})
    origin: Origin = "ai" if pl.get("origin") == "ai" else "rule"
    line, quote = _quote(x)
    confirmed = x.status == "confirmed"
    return ManualPartOut(
        id=x.id, status=x.status, origin=origin, label=AI_LABEL if origin == "ai" else RULE_LABEL,
        part_number=str(pl.get("part_number") or ""),
        catalog_number=(p.catalog_number if confirmed and p.catalog_number else pl.get("catalog_number")),
        series=(p.catalog_series if confirmed and p.catalog_number else pl.get("series")),
        description=pl.get("description"), quantity=pl.get("quantity"),
        manufacturer=(p.catalog_manufacturer if confirmed and p.catalog_manufacturer else pl.get("manufacturer")),
        document_id=x.source_document_id, page=int(pl.get("page") or 0), line=line or pl.get("line"),
        quote=quote, confidence=float(x.confidence), model=x.model,
        catalog_part_id=x.target_id if confirmed else None, reviewed_at=x.reviewed_at,
        review_reason=getattr(x, "review_reason", None), created_at=x.created_at)


def _squash(s: str) -> str:
    return "".join(s.split()).upper()


def check_confirmable(x: Any, machine_id: UUID, manufacturer: Optional[str]) -> tuple[str, str]:
    """Deterministic gate before a row reaches the catalog. Returns (manufacturer, part_number)."""
    from parser.documents import canonical_manufacturer, is_part_number
    from store import StoreInvalidTransition, StoreNotFound

    pl = x.payload or {}
    if (x.source_kind, x.target_table) != (SOURCE_KIND, TARGET_TABLE) or str(pl.get("machine_id")) != str(machine_id):
        raise StoreNotFound(f"manual part {x.id} not found for this machine",
                            details={"table": "extraction", "id": str(x.id)})

    def refuse(msg: str, **details):
        return StoreInvalidTransition(msg, details={"id": str(x.id), "to": "confirmed", **details})

    if x.status != "proposed":
        raise refuse(f"row is {x.status}, not proposed", **{"from": x.status})
    pn = str(pl.get("part_number") or "")
    if not is_part_number(pn):
        raise refuse("row has no valid part number")
    _, quote = _quote(x)
    if not quote or not pl.get("page") or _squash(pn) not in _squash(quote):
        raise refuse("row has no quoted line from the manual that names the part number")
    named = canonical_manufacturer(pl.get("manufacturer"))
    given = canonical_manufacturer(manufacturer)
    if named and given and named != given:
        raise HTTPException(422, f"The manual names {named} as the manufacturer")
    mfr = named or given
    if not mfr:
        raise HTTPException(422, "Name the manufacturer: the manual does not")
    return mfr, pn


# ---- routes -------------------------------------------------------------------------------

def _require_machine(principal, machine_id: UUID) -> None:
    from store import machines

    with tenant_db(principal) as s:
        machines.get(s, machine_id)  # 404 for a missing or other-tenant machine


@router.post("/machines/{machine_id}/manuals", status_code=202, response_model=JobAccepted)
async def upload_manual(machine_id: UUID, request: Request, idempotency_key: Optional[str] = Header(default=None),
                        principal=Depends(require("ingest:write"))):
    from parser.documents import is_pdf

    idem = _idem(idempotency_key)
    filename, data, fields = await read_upload(request, MANUAL_MAX_BYTES, fields=("hint",))
    if PurePath(filename or "").suffix.lower() != ".pdf" or not is_pdf(data):
        raise HTTPException(415, "Manuals must be PDF files")
    await run_in_threadpool(_require_machine, principal, machine_id)
    ref = await run_in_threadpool(_store_document, data, filename, principal.tenant_id)
    params = {"document_ref": ref, "filename": PurePath(filename).name, "machine_id": str(machine_id),
              "user_id": principal.user_id, "hint": (fields.get("hint") or "").strip()[:200] or None,
              **({} if principal.has_scope("ai:use") else {"use_ai": False})}
    accepted = await _accept(JOB_KIND, params, idem, principal.tenant_id)
    return JSONResponse(status_code=202, content=accepted.model_dump())


@router.get("/machines/{machine_id}/manuals", response_model=ManualListOut)
def list_manuals(machine_id: UUID, principal=Depends(require("plant:read"))) -> ManualListOut:
    import store.manual_parts as manual_parts

    with tenant_db(principal) as s:
        got = manual_parts.list_manuals(s, machine_id)
    return ManualListOut(items=[ManualOut(document_id=m.document_id, filename=m.filename, size_bytes=m.size_bytes,
                                          created_at=m.created_at, proposed=m.proposed, confirmed=m.confirmed,
                                          rejected=m.rejected) for m in got])


@router.get("/machines/{machine_id}/manuals/{document_id}/pages/{page}", response_model=ManualPageOut)
def manual_page(machine_id: UUID, document_id: UUID, page: int,
                principal=Depends(require("plant:read"))) -> ManualPageOut:
    import store.manual_parts as manual_parts
    from jobqueue import get_documents
    from parser.documents import read_pdf
    from store import documents

    with tenant_db(principal) as s:
        rows = manual_parts.list_for_machine(s, machine_id, document_id=document_id, limit=1).items
        if not rows:
            raise HTTPException(404, "Manual not found for this machine")
        doc = documents.get(s, document_id)
    pdf = read_pdf(get_documents().get(doc.storage_ref, principal.tenant_id))
    if not 1 <= page <= len(pdf.pages):
        raise HTTPException(404, "Page not found in this manual")
    return ManualPageOut(document_id=document_id, page=page, page_count=pdf.page_count,
                         lines=list(pdf.page(page).lines))


@router.get("/machines/{machine_id}/manual-parts", response_model=ManualPartPage)
def list_manual_parts(machine_id: UUID, status: Optional[Status] = None, document_id: Optional[UUID] = None,
                      cursor: Optional[str] = None, limit: int = Query(default=100, ge=1, le=500),
                      principal=Depends(require("plant:read"))) -> ManualPartPage:
    import store.manual_parts as manual_parts

    with tenant_db(principal) as s:
        page = manual_parts.list_for_machine(s, machine_id, status=status, document_id=document_id,
                                             cursor=cursor, limit=limit)
    # One upload's rows share created_at (one transaction): group by upload, then page order.
    items = sorted((part_out(p) for p in page.items),
                   key=lambda r: (r.created_at.isoformat() if r.created_at else "", str(r.document_id), r.page,
                                  r.line or 0))
    return ManualPartPage(items=items, next_cursor=page.next_cursor)


def _row(s, machine_id: UUID, extraction_id: UUID):
    """The extraction if it is a manual part row of this machine, else StoreNotFound (404)."""
    from store import StoreNotFound, extractions

    x = extractions.get(s, extraction_id)  # 404 for a missing or other-tenant row
    pl = x.payload or {}
    if (x.source_kind, x.target_table) != (SOURCE_KIND, TARGET_TABLE) or str(pl.get("machine_id")) != str(machine_id):
        raise StoreNotFound(f"manual part {extraction_id} not found for this machine",
                            details={"table": "extraction", "id": str(extraction_id)})
    return x


def _wrap(x, manufacturer: Optional[str] = None, part_number: Optional[str] = None):
    from parser import normalize_catalog_number
    from store.manual_parts import ManualPart

    base, series = normalize_catalog_number(part_number) if part_number else (None, None)
    return ManualPart(extraction=x, catalog_manufacturer=manufacturer, catalog_number=base, catalog_series=series)


@router.post("/machines/{machine_id}/manual-parts/{extraction_id}/confirm", response_model=ManualPartOut)
def confirm_manual_part(machine_id: UUID, extraction_id: UUID, body: ConfirmManualPartIn,
                        principal=Depends(require("review:write"))) -> ManualPartOut:
    from store import catalog, extractions, service_session

    with tenant_db(principal) as s:
        x = _row(s, machine_id, extraction_id)
    manufacturer, part_number = check_confirmable(x, machine_id, body.manufacturer)
    reviewer = UUID(str(principal.user_id))
    with service_session(db.get_engine()) as svc:
        part_id = catalog.ensure_part(svc, manufacturer, part_number)
        with tenant_db(principal) as s:   # row lock + status check: a concurrent decision wins cleanly
            done = extractions.confirm(s, extraction_id, reviewer, target_id=part_id)
    return part_out(_wrap(done, manufacturer, part_number))


@router.post("/machines/{machine_id}/manual-parts/{extraction_id}/reject", response_model=ManualPartOut)
def reject_manual_part(machine_id: UUID, extraction_id: UUID, body: RejectManualPartIn,
                       principal=Depends(require("review:write"))) -> ManualPartOut:
    from store import extractions

    with tenant_db(principal) as s:
        _row(s, machine_id, extraction_id)
        done = extractions.reject(s, extraction_id, UUID(str(principal.user_id)), reason=body.reason)
    return part_out(_wrap(done))


__all__ = ["AI_LABEL", "JOB_KIND", "MANUAL_MAX_BYTES", "RULE_LABEL", "check_confirmable", "part_out", "router"]
