"""Troubleshooting v1 (brief 73): fault-code library and "ask about this machine".

POST /machines/{id}/fault-codes/extract                          read a manual already on file -> 202 + job
POST /machines/{id}/fault-codes/manuals                          upload a manual PDF -> 202 + job
GET  /machines/{id}/fault-codes                                  the confirmed library (machine + same model)
GET  /machines/{id}/fault-codes/lookup?code=                     one code, any spelling
GET  /machines/{id}/fault-codes/proposals                        rows waiting for review (with page + quote)
POST /machines/{id}/fault-codes/proposals/{extraction_id}/confirm  a person accepts a row -> library
POST /machines/{id}/fault-codes/proposals/{extraction_id}/reject   a person rejects a row, with a reason
POST /machines/{id}/troubleshoot                                 fault code and / or question -> cited answer

Job kind ``extract_fault_codes`` (worker.jobs_troubleshoot). The assistant (ai.features.troubleshoot)
calls read-only tools over this machine's facts; fixed rules screen the question, drop uncited or
unsafe items, build the parts panel (lifecycle, spares on the shelf) and the safety block. It never
says a part is compatible and never writes to a plant system. Without an AI provider the answer still
carries the fault table entry, parts, last time and safety lines.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import PurePath
from types import SimpleNamespace
from typing import Any, Callable, Literal, Optional, Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from ..db import tenant_db
from ..deps import read_upload, require
from ..passage_search import with_meaning
from .jobs import JobAccepted, _accept, _idem, _store_document

router = APIRouter(tags=["troubleshoot"])
log = logging.getLogger("api.troubleshoot")

JOB_KIND = "extract_fault_codes"
MANUAL_MAX_BYTES = 25 * 1024 * 1024
SOURCE_KIND = "manual_pdf"
TARGET_TABLE = "fault_code"
AI_LABEL = "AI suggestion · needs review"
RULE_LABEL = "Read from fault table · needs review"
SCAN_LABEL = "Read from a scan · needs review"
MAX_MANUALS = 5
MAX_DEVICES = 200
MAX_STOCK_ROWS = 2000

Status = Literal["proposed", "confirmed", "rejected"]


# ---- schemas ------------------------------------------------------------------------------

class ExtractIn(BaseModel):
    document_id: UUID = Field(description="A manual already uploaded for this tenant (e.g. for its parts list)")


class FaultCodeOut(BaseModel):
    id: UUID
    code: str = Field(description="As printed in the manual")
    meaning: Optional[str]
    causes: list[str]
    remedy: Optional[str]
    document_id: Optional[UUID]
    manual: Optional[str] = Field(description="Manual file name")
    page: int
    line: Optional[int]
    quote: str = Field(description="The exact line(s) of the manual this row came from")
    origin: Literal["rule", "ai", "hand"]
    shared_by_model: bool = Field(description="True when the row came from another machine of the same model")


class FaultCodeList(BaseModel):
    items: list[FaultCodeOut]


class FaultProposalOut(BaseModel):
    id: UUID
    status: str
    origin: Literal["rule", "ai", "hand"]
    label: str
    code: str
    meaning: Optional[str]
    causes: list[str]
    remedy: Optional[str]
    document_id: Optional[UUID]
    page: int
    line: Optional[int]
    quote: Optional[str]
    confidence: float
    model: Optional[str]
    fault_code_id: Optional[UUID] = Field(description="Set when confirmed")
    reviewed_at: Optional[datetime] = None
    review_reason: Optional[str] = None
    created_at: Optional[datetime] = None


class FaultProposalPage(BaseModel):
    items: list[FaultProposalOut]
    next_cursor: Optional[str] = None


class RejectIn(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class TroubleshootIn(BaseModel):
    fault_code: Optional[str] = Field(default=None, max_length=40)
    question: Optional[str] = Field(default=None, max_length=1000)
    language: Optional[str] = Field(default=None, max_length=16,
                                    description="Answer language the screen asks for (en | es; region tags like es-MX "
                                                "are fine). Wins over user_locale. Unsupported -> en.")
    user_locale: Optional[str] = Field(default=None, max_length=16,
                                       description="The member's saved locale (brief 131), used when language is unset")

    @model_validator(mode="after")
    def _one(self):
        if not (self.fault_code or "").strip() and not (self.question or "").strip():
            raise ValueError("give a fault code or a question")
        return self


class AnswerItem(BaseModel):
    text: str
    sources: list[str] = Field(description="Citation ids; every claim cites at least one")
    likelihood: Optional[Literal["high", "medium", "low"]] = None


class PartLineOut(BaseModel):
    catalog_number: str
    description: Optional[str]
    manufacturer: Optional[str]
    lifecycle_status: str
    lifecycle_source_url: Optional[str]
    qty_on_shelf: Optional[int] = Field(description="Usable count in the plant's storerooms; null when none checked")
    bins: list[str]
    why: str
    source: str


class LastTimeOut(BaseModel):
    work_order: str
    opened_at: Optional[str]
    closed_at: Optional[str]
    description: Optional[str]
    failure_code: Optional[str]
    downtime_minutes: Optional[int]
    source: str


class SafetyLineOut(BaseModel):
    key: Literal["loto", "guards", "high_voltage", "stored_energy", "read_only"]
    text: str = Field(description="Source-language text (always shown)")
    source: str
    translation: Optional[str] = Field(default=None, description="Fixed translation shown beside the source text")
    translation_language: Optional[str] = None


class CitationOut(BaseModel):
    id: str
    kind: Literal["manual", "fault_code", "machine", "part", "work_order", "plc"]
    label: str
    document_id: Optional[str] = None
    page: Optional[int] = None
    quote: Optional[str] = Field(default=None, description="The source's own words, in the source language")
    gist: Optional[str] = Field(default=None, description="Translated gist of the quote (answers in another language)")
    gist_label: Optional[str] = Field(default=None, description="Label marking the gist as a translation")


class FoundOut(BaseModel):
    source_id: str
    kind: Literal["manual", "line_main", "draft"]
    label: str
    quote: str = Field(description="The exact words on file")
    document_id: Optional[str] = None
    page: Optional[int] = None


class TroubleshootOut(BaseModel):
    machine_id: UUID
    fault_code: Optional[str]
    question: str
    refused: bool
    refusal: Optional[str]
    causes: list[AnswerItem] = Field(description="Likely causes, most likely first")
    checks: list[AnswerItem] = Field(description="Checks to do first")
    fix_steps: list[AnswerItem] = Field(description="Fix steps from the manual")
    parts: list[PartLineOut] = Field(description="Parts that may be needed, with lifecycle and spares on the shelf")
    last_time: list[LastTimeOut] = Field(description="Similar past work orders: what fixed it last time")
    safety: list[SafetyLineOut]
    citations: list[CitationOut]
    found: list[FoundOut] = Field(default_factory=list,
                                  description="Where the files answer in their own words: line main, then manual "
                                              "pages. Found with or without AI")
    might_be: list[FoundOut] = Field(default_factory=list,
                                     description="Only when nothing on file answers: manual pages that share some of "
                                                 "the question, in their own words. Never an answer")
    not_covered: Optional[str] = Field(description="Set when the sources on file do not cover the question")
    ai_status: Literal["used", "not_needed", "failed", "unparsed", "not_configured"]
    language: Literal["en", "es"] = Field(default="en", description="Language of the model-written text")
    refusal_translated: Optional[str] = Field(default=None, description="Fixed translation beside the refusal")
    not_covered_translated: Optional[str] = Field(default=None, description="Fixed translation beside not_covered")
    label: str = Field(default="AI explanation · cites its sources · a person decides",
                       description="Trust label to show with the answer")


# ---- mapping (pure: unit-tested without a database) ---------------------------------------

def _quote(x: Any) -> tuple[Optional[int], Optional[str]]:
    for e in x.evidence or []:
        if e.kind == "text_span" and e.excerpt:
            line = (e.locator or {}).get("line")
            return (line if isinstance(line, int) else None), e.excerpt
    return None, None


def proposal_out(x: Any) -> FaultProposalOut:
    pl = dict(x.payload or {})
    origin = pl.get("origin") if pl.get("origin") in ("ai", "hand") else "rule"
    line, quote = _quote(x)
    label = {"ai": AI_LABEL, "hand": "Added by hand"}.get(origin, SCAN_LABEL if pl.get("from_scan") else RULE_LABEL)
    return FaultProposalOut(
        id=x.id, status=x.status, origin=origin, label=label,
        code=str(pl.get("code") or ""), meaning=pl.get("meaning"), causes=[str(c) for c in pl.get("causes") or []],
        remedy=pl.get("remedy"), document_id=x.source_document_id, page=int(pl.get("page") or 0),
        line=line or pl.get("line"), quote=quote, confidence=float(x.confidence), model=x.model,
        fault_code_id=x.target_id if x.status == "confirmed" else None, reviewed_at=x.reviewed_at,
        review_reason=getattr(x, "review_reason", None), created_at=x.created_at)


def fault_out(f: Any, machine_id: UUID) -> FaultCodeOut:
    return FaultCodeOut(id=f.id, code=f.code, meaning=f.meaning, causes=list(f.causes), remedy=f.remedy,
                        document_id=f.source_document_id, manual=getattr(f, "document_filename", None), page=f.page,
                        line=f.line, quote=f.quote, origin=f.origin,
                        shared_by_model=str(f.machine_id) != str(machine_id))


def build_context(machine: Any, *, devices: Sequence[Any] = (), key_parts: Sequence[Any] = (),
                  lifecycle: Optional[dict] = None, items: Optional[Sequence[Any]] = None,
                  faults: Sequence[Any] = (), manuals: Sequence[tuple[Any, Any]] = (),
                  orders: Sequence[Any] = ()):
    """Pure: store rows -> ai.features.troubleshoot.MachineContext. ``manuals`` = [(MachineManual, PdfDocument)]."""
    from ai.features.troubleshoot import (
        FaultCodeEntry, MachineContext, ManualPage, PartInfo, WorkOrderInfo,
    )
    from parser import normalize_catalog_number
    from rules.risk import LIFECYCLE_STATUSES

    from .risk import shelf_count

    lifecycle = lifecycle or {}
    parts = []
    for kp in key_parts:
        rec = lifecycle.get(kp.catalog_part_id)
        status = rec.status if rec is not None and rec.status in LIFECYCLE_STATUSES else "unknown"
        bins = []
        for it in items or ():
            base, _ = normalize_catalog_number(it.raw_catalog_number or it.catalog_number)
            if base == kp.catalog_number and it.bin_location and (it.qty_on_hand or 0) > 0:
                bins.append(it.bin_location)
        parts.append(PartInfo(kp.catalog_number, kp.description, kp.manufacturer, kp.series, status,
                              rec.source_url if rec is not None and status != "unknown" else None,
                              shelf_count(kp, items) if items is not None else None, tuple(dict.fromkeys(bins))))
    devs, firmware = [], []
    for d in devices:
        dv = getattr(d, "device", d)
        devs.append({"name": dv.name, "catalog_number": dv.catalog_number, "series": dv.series,
                     "vendor": dv.vendor, "firmware": dv.firmware, "is_controller": dv.is_controller})
        if dv.firmware:
            firmware.append(f"{dv.name} ({dv.catalog_number}) rev {dv.firmware}")
    titles = {str(m.document_id): (m.filename or "Manual") for m, _ in manuals}
    pages = [ManualPage(str(m.document_id), titles[str(m.document_id)], p.number, p.lines, getattr(p, "words", None))
             for m, pdf in manuals for p in pdf.pages]
    fcs = [FaultCodeEntry(str(f.id), f.code, f.meaning, tuple(f.causes), f.remedy,
                          str(f.source_document_id) if f.source_document_id else None,
                          getattr(f, "document_filename", None) or titles.get(str(f.source_document_id)), f.page,
                          f.quote) for f in faults]
    wos = [WorkOrderInfo(w.external_id, w.opened_at.isoformat() if w.opened_at else None,
                         w.closed_at.isoformat() if w.closed_at else None, w.description, w.failure_code,
                         w.downtime_minutes, w.type, w.part_ref) for w in orders]
    return MachineContext(str(machine.id), machine.name, getattr(machine, "oem", None), getattr(machine, "model", None),
                          getattr(machine, "category", None), firmware, devs, parts, fcs, pages, wos, [])


def load_context(s: Any, machine_id: UUID, tenant_id: str):
    """Everything the assistant may look at for one machine, bounded. Each section is best effort:
    a missing section means fewer sources, never a failed answer."""
    import store
    import store.fault_codes as fault_codes
    from ai.features.troubleshoot import WORDS_VERSION, decode_pages
    from jobqueue import get_documents
    from parser.documents import read_pdf

    machine = store.machines.get(s, machine_id)      # 404 for a missing or other-tenant machine

    def safe(fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except store.StoreNotFound:
            raise
        except Exception as exc:  # noqa: BLE001 - one missing source never fails the answer
            log.warning("troubleshoot_context_section_failed", extra={"error_class": type(exc).__name__})
            return default

    devices = safe(lambda: store.devices.list_by_machine(s, machine_id, limit=MAX_DEVICES).items, [])
    kparts = safe(lambda: store.risk_scores.key_parts(s, machine_id), [])
    life = safe(lambda: store.catalog.latest_lifecycle(s, [k.catalog_part_id for k in kparts]), {}) if kparts else {}

    def stock():
        ids = store.risk_scores.plant_storeroom_ids(s, machine_id)
        if not ids:
            return None
        out: list = []
        for sid in ids:
            out += [r.item for r in store.storeroom.list(s, sid, limit=500).items]
            if len(out) >= MAX_STOCK_ROWS:
                break
        return out

    items = safe(stock, None)
    faults = safe(lambda: fault_codes.list_for_machine(s, machine_id), [])
    orders = safe(lambda: store.risk_scores.machine_history(s, machine_id), [])
    manuals = []
    found = safe(lambda: fault_codes.machine_manuals(s, machine_id, limit=MAX_MANUALS), [])
    stored = safe(lambda: store.manual_words.load(s, [m.document_id for m in found], WORDS_VERSION), {})
    for m in found:
        if m.document_id in stored:          # worked out when it was read: the file is not opened
            manuals.append((m, SimpleNamespace(pages=decode_pages(stored[m.document_id]))))
            continue
        try:
            manuals.append((m, read_pdf(get_documents().get(m.storage_ref, tenant_id))))
        except Exception as exc:  # noqa: BLE001 - missing or unreadable file: search the other manuals
            log.warning("troubleshoot_manual_unreadable", extra={"error_class": type(exc).__name__})
    ctx = build_context(machine, devices=devices, key_parts=kparts, lifecycle=life, items=items, faults=faults,
                        manuals=manuals, orders=orders)
    return with_meaning(ctx, s, [m.document_id for m, _ in manuals])


def get_context_loader() -> Callable[[Any, UUID], Any]:
    """Overridable in tests. Returns (principal, machine_id) -> MachineContext."""
    def _load(principal, machine_id: UUID):
        with tenant_db(principal) as s:
            ctx = load_context(s, machine_id, principal.tenant_id)
            try:  # brief 128: line main first (the asker's own drafts labelled "draft")
                from dataclasses import replace
                from .line_members import line_sources_for_machine
                ctx = replace(ctx, line_sources=line_sources_for_machine(s, machine_id))
            except (TypeError, ValueError, AttributeError):
                pass  # a stubbed context or session without line main (tests)
            return ctx
    return _load


def get_troubleshoot_llm():
    """The provider, or None when none is configured (the answer then comes from the data alone)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def answer_out(machine_id: UUID, a: Any, ai_status: Optional[str] = None,
               found: Sequence[Any] = (), might_be: Sequence[Any] = ()) -> TroubleshootOut:
    from ai.features.troubleshoot import answer_dict

    d = answer_dict(a)
    return TroubleshootOut(
        machine_id=machine_id, fault_code=d["fault_code"], question=d["question"], refused=d["refused"],
        refusal=d["refusal"], causes=d["causes"], checks=d["checks"], fix_steps=d["fix_steps"], parts=d["parts"],
        last_time=d["last_time"], safety=d["safety"], citations=d["citations"], not_covered=d["not_covered"],
        ai_status=ai_status or d["ai_status"], language=d.get("language", "en"),
        refusal_translated=d.get("refusal_translated"), not_covered_translated=d.get("not_covered_translated"),
        found=[f.__dict__ for f in found], might_be=[f.__dict__ for f in might_be])


def answer_language(language: Optional[str], user_locale: Optional[str]) -> str:
    """The answer language: the screen's ``language`` when given, else the member's ``user_locale``, else English.
    Unsupported values fall back to English (``ai.features.troubleshoot.locale.normalize_language``)."""
    from ai.features.troubleshoot import locale

    chosen = (language or "").strip() or (user_locale or "").strip() or None
    return locale.normalize_language(chosen)


def _log_usage(principal: Any, a: Any, latency_ms: int) -> None:
    import store
    from ai.features.troubleshoot import FEATURE

    from .. import db

    if not a.model or not (a.usage.input_tokens or a.usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=a.model,
                                      input_tokens=a.usage.input_tokens, output_tokens=a.usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


# ---- routes -------------------------------------------------------------------------------

def _require_machine(principal, machine_id: UUID) -> None:
    import store

    with tenant_db(principal) as s:
        store.machines.get(s, machine_id)


@router.post("/machines/{machine_id}/fault-codes/extract", status_code=202, response_model=JobAccepted)
async def extract_fault_codes(machine_id: UUID, body: ExtractIn, idempotency_key: Optional[str] = Header(default=None),
                              principal=Depends(require("ingest:write"))):
    import store

    def check():
        with tenant_db(principal) as s:
            store.machines.get(s, machine_id)
            doc = store.documents.get(s, body.document_id)   # 404 for another tenant's document
        if getattr(doc, "kind", "manual") != "manual":
            raise HTTPException(415, "Fault codes are read from manuals (PDF)")

    idem = _idem(idempotency_key)
    await run_in_threadpool(check)
    params = {"machine_id": str(machine_id), "user_id": principal.user_id, "document_id": str(body.document_id),
              **({} if principal.has_scope("ai:use") else {"use_ai": False})}
    accepted = await _accept(JOB_KIND, params, idem, principal.tenant_id)
    return JSONResponse(status_code=202, content=accepted.model_dump())


@router.post("/machines/{machine_id}/fault-codes/manuals", status_code=202, response_model=JobAccepted)
async def upload_fault_manual(machine_id: UUID, request: Request, idempotency_key: Optional[str] = Header(default=None),
                              principal=Depends(require("ingest:write"))):
    from parser.documents import is_pdf

    idem = _idem(idempotency_key)
    filename, data, fields = await read_upload(request, MANUAL_MAX_BYTES, fields=("hint",))
    if PurePath(filename or "").suffix.lower() != ".pdf" or not is_pdf(data):
        raise HTTPException(415, "Manuals must be PDF files")
    await run_in_threadpool(_require_machine, principal, machine_id)
    ref = await run_in_threadpool(_store_document, data, filename, principal.tenant_id)
    params = {"machine_id": str(machine_id), "user_id": principal.user_id, "document_ref": ref,
              "filename": PurePath(filename).name, "hint": (fields.get("hint") or "").strip()[:200] or None,
              **({} if principal.has_scope("ai:use") else {"use_ai": False})}
    accepted = await _accept(JOB_KIND, params, idem, principal.tenant_id)
    return JSONResponse(status_code=202, content=accepted.model_dump())


@router.get("/machines/{machine_id}/fault-codes", response_model=FaultCodeList)
def list_fault_codes(machine_id: UUID, principal=Depends(require("plant:read"))) -> FaultCodeList:
    import store.fault_codes as fault_codes

    with tenant_db(principal) as s:
        got = fault_codes.list_for_machine(s, machine_id)
    return FaultCodeList(items=[fault_out(f, machine_id) for f in got])


@router.get("/machines/{machine_id}/fault-codes/lookup", response_model=FaultCodeList)
def lookup_fault_code(machine_id: UUID, code: str = Query(min_length=1, max_length=40),
                      principal=Depends(require("plant:read"))) -> FaultCodeList:
    import store.fault_codes as fault_codes

    with tenant_db(principal) as s:
        got = fault_codes.lookup(s, machine_id, code)
    return FaultCodeList(items=[fault_out(f, machine_id) for f in got])


@router.get("/machines/{machine_id}/fault-codes/proposals", response_model=FaultProposalPage)
def list_fault_proposals(machine_id: UUID, status: Optional[Status] = None, document_id: Optional[UUID] = None,
                         cursor: Optional[str] = None, limit: int = Query(default=100, ge=1, le=500),
                         principal=Depends(require("plant:read"))) -> FaultProposalPage:
    import store.fault_codes as fault_codes

    with tenant_db(principal) as s:
        page = fault_codes.list_proposals(s, machine_id, status=status, document_id=document_id, cursor=cursor,
                                          limit=limit)
    items = sorted((proposal_out(x) for x in page.items),
                   key=lambda r: (r.created_at.isoformat() if r.created_at else "", str(r.document_id), r.page,
                                  r.line or 0))
    return FaultProposalPage(items=items, next_cursor=page.next_cursor)


def _proposal(s, machine_id: UUID, extraction_id: UUID):
    from store import StoreNotFound, extractions

    x = extractions.get(s, extraction_id)
    if (x.source_kind, x.target_table) != (SOURCE_KIND, TARGET_TABLE) or \
            str((x.payload or {}).get("machine_id")) != str(machine_id):
        raise StoreNotFound(f"fault code proposal {extraction_id} not found for this machine",
                            details={"table": "extraction", "id": str(extraction_id)})
    return x


@router.post("/machines/{machine_id}/fault-codes/proposals/{extraction_id}/confirm", response_model=FaultCodeOut)
def confirm_fault_code(machine_id: UUID, extraction_id: UUID,
                       principal=Depends(require("review:write"))) -> FaultCodeOut:
    import store.fault_codes as fault_codes

    with tenant_db(principal) as s:
        _proposal(s, machine_id, extraction_id)
        row = fault_codes.confirm(s, extraction_id, UUID(str(principal.user_id)))
    return fault_out(row, machine_id)


@router.post("/machines/{machine_id}/fault-codes/proposals/{extraction_id}/reject", response_model=FaultProposalOut)
def reject_fault_code(machine_id: UUID, extraction_id: UUID, body: RejectIn,
                      principal=Depends(require("review:write"))) -> FaultProposalOut:
    from store import extractions

    with tenant_db(principal) as s:
        _proposal(s, machine_id, extraction_id)
        done = extractions.reject(s, extraction_id, UUID(str(principal.user_id)), reason=body.reason)
    return proposal_out(done)


@router.post("/machines/{machine_id}/troubleshoot", response_model=TroubleshootOut)
def troubleshoot_machine(machine_id: UUID, body: TroubleshootIn, principal=Depends(require("ai:use")),
                         loader=Depends(get_context_loader), llm=Depends(get_troubleshoot_llm)) -> TroubleshootOut:
    from ai.features.troubleshoot import attach_found, attach_might_be, screen_question, troubleshoot

    if not principal.has_scope("plant:read"):    # the answer reads the machine's data
        raise HTTPException(403, "Missing scope: plant:read")
    question = (body.question or "").strip()
    code = (body.fault_code or "").strip() or None
    lang = answer_language(body.language, body.user_locale)
    screen = screen_question(" ".join(x for x in (question, code) if x))
    if screen.refused:            # refused before anything is loaded or any model is called
        _require_machine(principal, machine_id)
        return answer_out(machine_id, troubleshoot(None, None, question=question, fault_code=code, language=lang))
    ctx = loader(principal, machine_id)
    started = time.monotonic()
    a = troubleshoot(llm, ctx, question=question, fault_code=code, language=lang)
    _log_usage(principal, a, int((time.monotonic() - started) * 1000))
    found = attach_found(ctx, a)
    maybe = attach_might_be(ctx, a, found)
    return answer_out(machine_id, a, "not_configured" if llm is None else None, found, maybe)


__all__ = ["AI_LABEL", "JOB_KIND", "RULE_LABEL", "TroubleshootOut", "answer_language", "answer_out", "build_context",
           "get_context_loader", "get_troubleshoot_llm", "load_context", "proposal_out", "router"]
