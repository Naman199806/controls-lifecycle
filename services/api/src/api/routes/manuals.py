"""OEM manuals and spare-parts lists for a machine (brief 66).

POST /machines/{id}/manuals                              upload a PDF -> 202 + job (extract_manual_parts)
GET  /machines/{id}/manuals                              manuals read for the machine, with row counts
GET  /machines/{id}/manuals/{document_id}/pages/{n}      one page's extracted text (evidence viewer)
GET  /machines/{id}/manual-parts                         part rows (proposed / confirmed / rejected)
POST /machines/{id}/manual-parts/{extraction_id}/confirm a person accepts a row -> machine spare-parts list
POST /machines/{id}/manual-parts/{extraction_id}/reject  a person rejects a row, with a reason
GET  /machines/{id}/manuals/{document_id}/pages/{n}/picture   one page drawn as a picture (scans, brief 332)
GET  /machines/{id}/manual-values/{extraction_id}/picture     the place on a scan a value was read from
POST /machines/{id}/manuals/{document_id}/parts          a person adds a part by hand from a page
POST /machines/{id}/manuals/{document_id}/fault-codes    a person adds a fault code by hand from a page
POST /machines/{id}/manuals/{document_id}/read-scan      go on reading scanned pages that stopped -> 202 + job

Rows read by the parts-table rules and rows the AI proposed both wait in the review queue. Confirm is a
person's action behind deterministic checks (quote on file, valid part number, manufacturer named); it
records the catalog part, never compatibility. Read-only toward plant systems.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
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
SCAN_LABEL = "Read from a scan · needs review"
HAND_LABEL = "Added by hand"
SCAN_JOB_KIND = "read_manual_scans"
STALLED_AFTER_S = 180       # a scan that saved no page for this long can be continued by hand

Origin = Literal["rule", "ai", "hand"]
Status = Literal["proposed", "confirmed", "rejected"]


# ---- schemas ------------------------------------------------------------------------------

class UnreadTable(BaseModel):
    page: int
    reason: str = Field(description="coarse | tilted | handwriting | unclear")


class ManualOut(BaseModel):
    document_id: UUID
    filename: Optional[str]
    size_bytes: Optional[int]
    created_at: datetime
    proposed: int
    confirmed: int
    rejected: int
    page_count: Optional[int] = Field(default=None, description="Pages in the file; null for older uploads")
    text_pages: Optional[int] = Field(default=None, description="Pages with text")
    scan_pages: int = Field(default=0, description="Pages with no text: pictures, read by OCR")
    scan_done: int = Field(default=0, description="Scanned pages tried so far")
    scan_failed: int = Field(default=0, description="Scanned pages that could not be read")
    scan_state: str = Field(default="none", description="none | reading | done | unavailable")
    scan_stalled: bool = Field(default=False, description="Reading, but no page saved for a while")
    codes_found: int = Field(default=0, description="Fault codes read from the scanned pages")
    unread_tables: list[UnreadTable] = Field(default_factory=list,
                                             description="Scanned pages that look like a table but gave no rows")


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
    from_scan: bool = Field(default=False, description="Read by OCR from a page that is only a picture")
    ocr_confidence: Optional[float] = Field(default=None, description="The OCR engine's lowest word confidence")
    low_confidence: bool = Field(default=False, description="Hard to read: compare with the picture")


class ManualPartPage(BaseModel):
    items: list[ManualPartOut]
    next_cursor: Optional[str] = None


class ManualPageOut(BaseModel):
    document_id: UUID
    page: int
    page_count: int
    lines: list[str]
    scanned: bool = Field(default=False, description="The page has no text: look at its picture")


class PictureOut(BaseModel):
    image: str = Field(description="data: URL of a PNG")


class HandPartIn(BaseModel):
    page: int = Field(ge=1)
    part_number: str = Field(min_length=1, max_length=80)
    manufacturer: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=300)
    quantity: Optional[int] = Field(default=None, ge=1, le=100_000)


class HandFaultIn(BaseModel):
    page: int = Field(ge=1)
    code: str = Field(min_length=1, max_length=12)
    meaning: Optional[str] = Field(default=None, max_length=1000)
    cause: Optional[str] = Field(default=None, max_length=1000)
    remedy: Optional[str] = Field(default=None, max_length=2000)


class HandFaultOut(BaseModel):
    id: UUID
    code: str
    page: int
    meaning: Optional[str]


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
    if pl.get("origin") == "hand":
        origin = "hand"
    from_scan = bool(pl.get("from_scan"))
    sure = pl.get("ocr_confidence") if from_scan else None
    label = {"ai": AI_LABEL, "hand": HAND_LABEL}.get(origin, SCAN_LABEL if from_scan else RULE_LABEL)
    return ManualPartOut(
        id=x.id, status=x.status, origin=origin, label=label, from_scan=from_scan, ocr_confidence=sure,
        low_confidence=sure is not None and sure < 0.8,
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


def _manual_out(m: Any, scan: Any, now: datetime) -> ManualOut:
    out = ManualOut(document_id=m.document_id, filename=m.filename, size_bytes=m.size_bytes,
                    created_at=m.created_at, proposed=m.proposed, confirmed=m.confirmed, rejected=m.rejected)
    if scan is None:
        return out
    stalled = scan.scan_state == "reading" and (now - scan.updated_at).total_seconds() > STALLED_AFTER_S
    return out.model_copy(update=dict(
        page_count=scan.page_count, text_pages=scan.text_pages, scan_pages=len(scan.scan_pages),
        scan_done=scan.scan_done, scan_failed=scan.scan_failed, scan_state=scan.scan_state, scan_stalled=stalled,
        codes_found=scan.codes_found,
        unread_tables=[UnreadTable(**u) for u in scan.unread_tables]))


@router.get("/machines/{machine_id}/manuals", response_model=ManualListOut)
def list_manuals(machine_id: UUID, principal=Depends(require("plant:read"))) -> ManualListOut:
    import store.manual_parts as manual_parts
    import store.manual_scans as manual_scans

    with tenant_db(principal) as s:
        got = manual_parts.list_manuals(s, machine_id)
        scans = {r.document_id: r for r in manual_scans.list_for_machine(s, machine_id)}
    now = datetime.now(timezone.utc)
    return ManualListOut(items=[_manual_out(m, scans.get(m.document_id), now) for m in got])


def _manual(s, machine_id: UUID, document_id: UUID):
    """(document, scan record or None) of a manual of this machine, else 404."""
    import store.manual_parts as manual_parts
    import store.manual_scans as manual_scans
    from store import documents

    if not any(m.document_id == document_id for m in manual_parts.list_manuals(s, machine_id, limit=500)):
        raise HTTPException(404, "Manual not found for this machine")
    return documents.get(s, document_id), manual_scans.get(s, machine_id, document_id)


def _bytes(principal, doc) -> bytes:
    from jobqueue import get_documents

    return get_documents().get(doc.storage_ref, principal.tenant_id)


def _data_url(png_b64: str) -> str:
    return f"data:image/png;base64,{png_b64}"


@router.get("/machines/{machine_id}/manuals/{document_id}/pages/{page}", response_model=ManualPageOut)
def manual_page(machine_id: UUID, document_id: UUID, page: int,
                principal=Depends(require("plant:read"))) -> ManualPageOut:
    from parser.documents import read_pdf
    from parser.documents.scan import page_has_text

    with tenant_db(principal) as s:
        doc, _ = _manual(s, machine_id, document_id)
    pdf = read_pdf(_bytes(principal, doc))
    if not 1 <= page <= len(pdf.pages):
        raise HTTPException(404, "Page not found in this manual")
    found = pdf.page(page)
    return ManualPageOut(document_id=document_id, page=page, page_count=pdf.page_count,
                         lines=list(found.lines), scanned=not page_has_text(found))


@router.get("/machines/{machine_id}/manuals/{document_id}/pages/{page}/picture", response_model=PictureOut)
def manual_page_picture(machine_id: UUID, document_id: UUID, page: int,
                        principal=Depends(require("plant:read"))) -> PictureOut:
    from parser.documents.scan import OcrError, page_picture_png

    with tenant_db(principal) as s:
        doc, _ = _manual(s, machine_id, document_id)
    try:
        png = page_picture_png(_bytes(principal, doc), page)
    except (IndexError, OcrError):
        raise HTTPException(404, "That page cannot be shown") from None
    return PictureOut(image=_data_url(base64.b64encode(png).decode()))


@router.get("/machines/{machine_id}/manual-values/{extraction_id}/picture", response_model=PictureOut)
def manual_value_picture(machine_id: UUID, extraction_id: UUID,
                         principal=Depends(require("plant:read"))) -> PictureOut:
    """The place on the scanned page a part or fault code was read from."""
    from store import extractions

    with tenant_db(principal) as s:
        x = extractions.get(s, extraction_id)
    if x.source_kind == SOURCE_KIND and str((x.payload or {}).get("machine_id")) == str(machine_id):
        for e in x.evidence or []:
            if e.kind == "image_region" and (e.locator or {}).get("png"):
                return PictureOut(image=_data_url(e.locator["png"]))
    raise HTTPException(404, "No picture was kept for this value")


def _page_of(principal, doc, scan, page: int) -> None:
    from parser.documents import read_pdf

    count = scan.page_count if scan is not None else read_pdf(_bytes(principal, doc)).page_count
    if page > count:
        raise HTTPException(422, f"This manual has {count} pages")


def _typed(document_id: UUID, page: int, what: str):
    from store import EvidenceIn

    return [EvidenceIn("text_span", {"document_id": str(document_id), "page": page, "by_hand": True},
                       f"Added by hand from page {page}: {what}")]


@router.post("/machines/{machine_id}/manuals/{document_id}/parts", status_code=201, response_model=ManualPartOut)
def add_part(machine_id: UUID, document_id: UUID, body: HandPartIn,
             principal=Depends(require("review:write"))) -> ManualPartOut:
    """A person types a part from a page. Saving is their yes; the page is its source."""
    from parser import normalize_catalog_number
    from parser.documents import canonical_manufacturer, is_part_number
    from store import catalog, extractions, service_session
    import store.manual_parts as manual_parts

    pn = body.part_number.strip()
    if not is_part_number(pn):
        raise HTTPException(422, "That does not look like a part number")
    manufacturer = canonical_manufacturer(body.manufacturer)
    if not manufacturer:
        raise HTTPException(422, "Name the manufacturer")
    base, series = normalize_catalog_number(pn)
    with tenant_db(principal) as s:
        doc, scan = _manual(s, machine_id, document_id)
        rows = manual_parts.list_for_machine(s, machine_id, document_id=document_id, limit=500).items
    _page_of(principal, doc, scan, body.page)
    for r in rows:
        pl = r.extraction.payload
        if (pl.get("catalog_number"), pl.get("series"), pl.get("page")) == (base, series, body.page) \
                and r.extraction.status != "rejected":
            raise HTTPException(409, "That part from that page is already here: confirm or reject it in the list")
    reviewer = UUID(str(principal.user_id))
    with service_session(db.get_engine()) as svc:
        part_id = catalog.ensure_part(svc, manufacturer, pn)
        with tenant_db(principal) as s:
            x = extractions.propose(
                s, source_kind=SOURCE_KIND, target_table=TARGET_TABLE, source_document_id=document_id, confidence=1,
                payload={"machine_id": str(machine_id), "origin": "hand", "part_number": pn, "catalog_number": base,
                         "series": series, "description": (body.description or "").strip() or None,
                         "quantity": body.quantity, "manufacturer": manufacturer, "page": body.page, "line": None},
                evidence=_typed(document_id, body.page, pn))
            done = extractions.confirm(s, x.id, reviewer, target_id=part_id)
    return part_out(_wrap(done, manufacturer, pn))


@router.post("/machines/{machine_id}/manuals/{document_id}/fault-codes", status_code=201,
             response_model=HandFaultOut)
def add_fault_code(machine_id: UUID, document_id: UUID, body: HandFaultIn,
                   principal=Depends(require("review:write"))) -> HandFaultOut:
    from parser.documents.fault_codes import is_fault_code, normalize_fault_code, split_causes
    from store import extractions
    import store.fault_codes as fault_codes

    code = body.code.strip()
    if not is_fault_code(code):
        raise HTTPException(422, "That does not look like a fault code")
    meaning, remedy = ((v or "").strip() or None for v in (body.meaning, body.remedy))
    causes = list(split_causes(body.cause))
    if not (meaning or remedy or causes):
        raise HTTPException(422, "Type the meaning, the cause or the remedy from the manual")
    key = normalize_fault_code(code)
    with tenant_db(principal) as s:
        doc, scan = _manual(s, machine_id, document_id)
        known = fault_codes.existing_keys(s, machine_id, document_id)
    _page_of(principal, doc, scan, body.page)
    if (key, body.page) in known:
        raise HTTPException(409, "That code from that page is already here: see the review list")
    with tenant_db(principal) as s:
        x = extractions.propose(
            s, source_kind=SOURCE_KIND, target_table="fault_code", source_document_id=document_id, confidence=1,
            payload={"machine_id": str(machine_id), "origin": "hand", "code": code, "code_key": key,
                     "meaning": meaning, "causes": causes, "remedy": remedy, "page": body.page, "line": None},
            evidence=_typed(document_id, body.page, code))
        row = fault_codes.confirm(s, x.id, UUID(str(principal.user_id)))
    return HandFaultOut(id=row.id, code=row.code, page=row.page, meaning=row.meaning)


@router.post("/machines/{machine_id}/manuals/{document_id}/read-scan", status_code=202, response_model=JobAccepted)
async def read_scan(machine_id: UUID, document_id: UUID, principal=Depends(require("ingest:write"))):
    """Go on with a scan whose reading stopped (the server restarted, or the OCR program was missing)."""
    import store.manual_scans as manual_scans

    def prepare() -> None:
        with tenant_db(principal) as s:
            _, scan = _manual(s, machine_id, document_id)
            if scan is None or not scan.scan_pages or scan.scan_state == "done":
                raise HTTPException(409, "There are no scanned pages left to read")
            age = (datetime.now(timezone.utc) - scan.updated_at).total_seconds()
            if scan.scan_state == "reading" and age <= STALLED_AFTER_S:
                raise HTTPException(409, "This scan is being read now")
            manual_scans.set_state(s, scan.id, "reading")

    await run_in_threadpool(prepare)
    params = {"machine_id": str(machine_id), "document_id": str(document_id), "user_id": principal.user_id}
    accepted = await _accept(SCAN_JOB_KIND, params, None, principal.tenant_id)
    return JSONResponse(status_code=202, content=accepted.model_dump())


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
