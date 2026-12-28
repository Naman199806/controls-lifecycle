"""Engineering library and machine knowledge (brief 106).

Library (a line's controlled documents, any file type, with revisions)
GET   /library/layout                              kinds, file types, sections, FMEA types, DOE limits
GET   /lines/{id}/library                          items (kind, machine, tag, q filters; cursor paged)
POST  /lines/{id}/library                          upload a file as a new item (multipart: file, title, kind, tags...)
GET   /library/items/{id}                          one item with its revision history
PATCH /library/items/{id}                          title, kind, tags, description, machine link
POST  /library/items/{id}/revisions                upload the next revision (multipart: file, change_note, label)
POST  /library/revisions/{id}/release              release with a named approver (review:write); supersedes the old
GET   /library/revisions/{id}/file                 download (or ?inline=true to preview a PDF / image)
GET   /library/items/{id}/compare?a=&b=            metadata of two revisions side by side, what changed
GET   /lines/{id}/library/export.zip               the whole line library with index.csv
GET   /lines/{id}/designs                          designs and fixtures, plus brief 83 CAD parts (linked, not copied)
GET   /machines/{id}/library                       library items linked to the machine

FMEA (PFMEA / DFMEA / equipment FMEA)
GET   /lines/{id}/fmeas, POST /lines/{id}/fmeas    list / create (rows optional)
POST  /lines/{id}/fmeas/import                     XLSX import (common AIAG-VDA / AIAG 4th layouts)
GET   /fmeas/{id}, PUT /fmeas/{id}                 rows with AP, RPN and completeness computed by rules.fmea
POST  /fmeas/{id}/revisions                        new draft revision (rows copied)
POST  /fmeas/{id}/release                          named approver (review:write); rules.fmea checks must pass
GET   /fmeas/{id}/export.xlsx                      the app layout (imports back unchanged)
GET   /fmeas/{id}/suggestions                      brief 94 data-driven PFMEA proposals on the line, to accept
POST  /fmeas/{id}/suggestions/{pfmea_item_id}/accept   copy one proposal into this draft

DOE
GET   /lines/{id}/does, POST /lines/{id}/does      list / create (factors, responses, fraction, seed) -> design
GET   /does/{id}                                   study, design, results, analysis
PUT   /does/{id}/results                           enter results; rules.doe analyses them
GET   /does/{id}/runsheet.xlsx, /does/{id}/summary.pdf

Machine knowledge
GET   /machines/{id}/knowledge                     sections, pending AI suggestions, linked documents
PUT   /machines/{id}/knowledge/{section}           save a section (names the version edited: 409 if stale)
GET   /machines/{id}/knowledge/{section}/history   versions with who / when
POST  /machines/{id}/knowledge/{section}/restore   restore an old version (as a new version)
POST  /machines/{id}/knowledge/suggest             AI proposes cited additions (ai:use); never edits the page
POST  /knowledge/suggestions/{id}/decision         a person accepts (as is or edited) or rejects
GET   /machines/{id}/knowledge/export.md, export.pdf

rules.fmea and rules.doe decide AP, completeness, designs and statistics; AI only proposes cited knowledge.
Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import csv
import hashlib
import importlib
import io
import logging
import re
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import PurePath
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from rules import doe as rdoe
from rules import fmea as rfmea

from ..db import tenant_db
from ..deps import read_upload, require

router = APIRouter(tags=["library"])
log = logging.getLogger("api.library")

Kind = Literal["maintenance", "design", "fixture", "drawing", "fmea", "doe", "procedure", "other"]
RevStatus = Literal["draft", "released", "superseded"]
Section = Literal["overview", "known_issues", "settings", "tips", "contacts"]
FmeaType = Literal["pfmea", "dfmea", "efmea"]
KINDS: dict[str, str] = {"maintenance": "Maintenance", "design": "Design", "fixture": "Fixture", "drawing": "Drawing",
                         "fmea": "FMEA", "doe": "DOE", "procedure": "Procedure", "other": "Other"}
SECTIONS: dict[str, str] = {"overview": "Overview", "known_issues": "Known issues and fixes", "settings": "Settings",
                            "tips": "Tips", "contacts": "Contacts"}
MEDIA_TYPES: dict[str, str] = {
    ".pdf": "application/pdf", ".dwg": "image/vnd.dwg", ".dxf": "image/vnd.dxf", ".step": "model/step",
    ".stp": "model/step", ".igs": "model/iges", ".iges": "model/iges", ".stl": "model/stl",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel", ".csv": "text/csv",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword", ".txt": "text/plain", ".md": "text/markdown",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
}
PREVIEWABLE = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp"}
FILE_MAX_BYTES = 50 * 1024 * 1024
FMEA_XLSX_MAX_BYTES = 10 * 1024 * 1024
EXPORT_MAX_BYTES = 500 * 1024 * 1024
KNOWLEDGE_WINDOW_DAYS = 365
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ---- dependencies -------------------------------------------------------------------------------

def _mod(name: str):
    import store

    mod = getattr(store, name, None)
    if mod is None:
        try:
            mod = importlib.import_module(f"store.{name}")
        except ImportError:
            mod = None
    return mod


def _repo():
    mod = _mod("library")      # not re-exported by store/__init__ yet (see PR notes)
    if mod is None:
        raise HTTPException(503, "The engineering library is not available on this server yet")
    return mod


def get_knowledge_llm():
    """The provider, or None when none is configured (no suggestions then; people edit by hand)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _documents():
    from jobqueue.documents import get_documents

    return get_documents()


def _log_usage(principal: Any, feature: str, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=feature, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def _need_review(principal: Any) -> None:
    if not principal.has_scope("review:write"):
        raise HTTPException(403, "Missing scope: review:write (releasing needs an approver)")


# ---- schemas: library ---------------------------------------------------------------------------

class RevisionOut(BaseModel):
    id: UUID
    item_id: UUID
    label: str
    filename: Optional[str]
    media_type: Optional[str]
    size_bytes: Optional[int]
    sha256: Optional[str]
    has_body: bool
    change_note: Optional[str]
    status: RevStatus
    approver_name: Optional[str]
    released_by: Optional[UUID]
    released_at: Optional[datetime]
    superseded_at: Optional[datetime]
    created_at: datetime
    previewable: bool
    file_path: Optional[str] = Field(description="Download path; add ?inline=true to preview")


class ItemOut(BaseModel):
    id: UUID
    scope: Literal["line", "machine"]
    line_id: UUID
    line_name: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    kind: Kind
    kind_label: str
    title: str
    description: Optional[str]
    tags: list[str]
    rev_scheme: Literal["letter", "number"]
    cad_part_id: Optional[UUID]
    current_revision_id: Optional[UUID]
    current_label: Optional[str]
    latest_revision_id: Optional[UUID]
    latest_label: Optional[str]
    latest_status: Optional[RevStatus]
    revision_count: int
    created_at: datetime
    updated_at: datetime
    href: str
    revisions: Optional[list[RevisionOut]] = None


class ItemList(BaseModel):
    items: list[ItemOut]
    next_cursor: Optional[str] = None


class ItemPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    kind: Optional[Kind] = None
    tags: Optional[list[str]] = Field(default=None, max_length=20)
    description: Optional[str] = Field(default=None, max_length=2000)
    machine_id: Optional[UUID] = None
    unlink_machine: bool = False


class ReleaseIn(BaseModel):
    approver_name: str = Field(min_length=1, max_length=120, description="The named person who approves the release")


class FieldChange(BaseModel):
    field: str
    a: Optional[str]
    b: Optional[str]


class LibCompareOut(BaseModel):
    item_id: UUID
    a: RevisionOut
    b: RevisionOut
    changes: list[FieldChange]
    same_file: bool
    side_by_side: bool = Field(description="Both are PDFs or images: the UI shows them next to each other")


class CadLinkOut(BaseModel):
    id: UUID
    title: str
    status: str
    machine_id: Optional[UUID]
    href: str
    library_item_id: Optional[UUID]


class DesignsOut(BaseModel):
    items: list[ItemOut]
    cad_parts: list[CadLinkOut]


class LibLayoutOut(BaseModel):
    kinds: list[dict[str, str]]
    extensions: list[str]
    max_file_bytes: int
    sections: list[dict[str, str]]
    fmea_types: list[dict[str, str]]
    doe_max_factors: int
    doe_fractions: dict[str, list[int]]
    fmea_source: str
    doe_source: str


# ---- schemas: FMEA ------------------------------------------------------------------------------

class FmeaRowOut(BaseModel):
    row: rfmea.FmeaRow
    score: rfmea.RowScore
    issues: list[rfmea.FmeaIssue]
    source_pfmea_item_id: Optional[UUID] = None


class FmeaOut(BaseModel):
    id: UUID
    family_id: UUID
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    type: FmeaType
    type_label: str
    item_label: str
    title: str
    revision: str
    status: RevStatus
    change_note: Optional[str]
    approver_name: Optional[str]
    released_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    row_count: int
    rows: Optional[list[FmeaRowOut]] = None
    check: Optional[rfmea.DocumentCheck] = None
    history: Optional[list["FmeaHistoryOut"]] = None
    href: str
    xlsx_path: str


class FmeaHistoryOut(BaseModel):
    id: UUID
    revision: str
    status: RevStatus
    change_note: Optional[str]
    approver_name: Optional[str]
    released_at: Optional[datetime]
    created_at: datetime


class FmeaList(BaseModel):
    items: list[FmeaOut]
    next_cursor: Optional[str] = None


class FmeaRowIn(BaseModel):
    row: dict[str, Any]
    source_pfmea_item_id: Optional[UUID] = None


class FmeaCreateIn(BaseModel):
    type: FmeaType
    title: str = Field(min_length=1, max_length=300)
    machine_id: Optional[UUID] = None
    rows: list[FmeaRowIn] = Field(default_factory=list, max_length=rfmea.MAX_ROWS)


class FmeaUpdateIn(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    rows: list[FmeaRowIn] = Field(max_length=rfmea.MAX_ROWS)


class NewRevisionIn(BaseModel):
    change_note: str = Field(min_length=1, max_length=2000)


class FmeaImportOut(BaseModel):
    fmea: FmeaOut
    header_row: int
    imported: int
    skipped: int
    mapped: dict[str, str]
    unmapped: list[str]
    warnings: list[str]


class PfmeaSuggestionOut(BaseModel):
    pfmea_item_id: UUID
    status: str
    machine_name: Optional[str]
    fault_code: Optional[str]
    row: rfmea.FmeaRow
    score: rfmea.RowScore
    already_added: bool


class PfmeaSuggestionList(BaseModel):
    items: list[PfmeaSuggestionOut]
    note: str = ("Proposed from incidents and approved 8D root causes (brief 94). Accepting copies the row into this "
                 "draft; an engineer still confirms every rating.")


# ---- schemas: DOE -------------------------------------------------------------------------------

class ResponseDef(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    unit: str = Field(default="", max_length=20)
    goal: rdoe.Goal = "maximize"
    target: Optional[float] = None


class DoeCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    objective: Optional[str] = Field(default=None, max_length=2000)
    machine_id: Optional[UUID] = None
    factors: list[rdoe.Factor] = Field(min_length=1, max_length=rdoe.MAX_FACTORS)
    responses: list[ResponseDef] = Field(min_length=1, max_length=5)
    fraction: int = Field(default=0, ge=0, le=4)
    seed: Optional[int] = Field(default=None, ge=0, le=2**31 - 1, description="Run-order seed; random when omitted")


class DoeResultsIn(BaseModel):
    results: dict[str, dict[str, list[Optional[float]]]] = Field(
        description="{response: {std_order: [value per replicate]}}")
    alpha: float = Field(default=rdoe.DEFAULT_ALPHA, gt=0, lt=0.5)


class DoeOut(BaseModel):
    id: UUID
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    title: str
    objective: Optional[str]
    factors: list[rdoe.Factor]
    responses: list[ResponseDef]
    design: rdoe.Design
    results: dict[str, dict[str, list[Optional[float]]]]
    analysis: dict[str, rdoe.Analysis]
    analysis_errors: dict[str, str] = Field(default_factory=dict)
    status: Literal["designed", "running", "analysed"]
    created_at: datetime
    updated_at: datetime
    href: str
    runsheet_path: str
    pdf_path: str
    process_href: Optional[str]


class DoeList(BaseModel):
    items: list[DoeOut]
    next_cursor: Optional[str] = None


# ---- schemas: knowledge -------------------------------------------------------------------------

class LibSectionOut(BaseModel):
    section: Section
    title: str
    body: str
    version: int
    note: Optional[str]
    restored_from: Optional[int]
    suggestion_id: Optional[UUID]
    edited_by: Optional[UUID]
    edited_at: Optional[datetime]


class CiteOut(BaseModel):
    kind: Literal["incident", "report", "work_order", "answer"]
    id: str
    label: str
    href: Optional[str]


class LibSuggestionOut(BaseModel):
    id: UUID
    section: Section
    text: str
    cites: list[CiteOut]
    status: Literal["proposed", "accepted", "rejected"]
    accepted_text: Optional[str]
    model: Optional[str]
    label: str
    created_at: datetime
    decided_at: Optional[datetime]


class KnowledgeOut(BaseModel):
    machine_id: UUID
    machine_name: str
    line_id: Optional[UUID]
    sections: list[LibSectionOut]
    suggestions: list[LibSuggestionOut]
    documents: list[ItemOut]
    links: dict[str, Optional[str]]
    md_path: str
    pdf_path: str


class SectionIn(BaseModel):
    body: str = Field(max_length=50000)
    base_version: int = Field(ge=0, description="The version you edited; a newer save is a 409 conflict")
    note: Optional[str] = Field(default=None, max_length=500)


class RestoreIn(BaseModel):
    version: int = Field(ge=1)


class LibSuggestOut(BaseModel):
    ai_status: Literal["ok", "not_configured", "failed", "no_sources", "skipped"]
    message: Optional[str] = None
    created: list[LibSuggestionOut]
    dropped: list[str]
    sources_seen: int


class DecisionIn(BaseModel):
    decision: Literal["accept", "reject"]
    text: Optional[str] = Field(default=None, min_length=1, max_length=2000, description="Edited text to accept")


class LibDecisionOut(BaseModel):
    suggestion: LibSuggestionOut
    section: Optional[LibSectionOut]


# ---- mapping ------------------------------------------------------------------------------------

def _ext(name: Optional[str]) -> str:
    return PurePath(name or "").suffix.lower()


def rev_out(r: Any) -> RevisionOut:
    return RevisionOut(id=r.id, item_id=r.item_id, label=r.label, filename=r.filename, media_type=r.media_type,
                       size_bytes=r.size_bytes, sha256=r.sha256, has_body=r.body is not None,
                       change_note=r.change_note, status=r.status, approver_name=r.approver_name,
                       released_by=r.released_by, released_at=r.released_at, superseded_at=r.superseded_at,
                       created_at=r.created_at, previewable=(r.media_type or "") in PREVIEWABLE,
                       file_path=f"/library/revisions/{r.id}/file" if r.file_ref else None)


def item_out(i: Any, revisions: Optional[list[Any]] = None) -> ItemOut:
    return ItemOut(id=i.id, scope=i.scope, line_id=i.line_id, line_name=i.line_name, machine_id=i.machine_id,
                   machine_name=i.machine_name, kind=i.kind, kind_label=KINDS.get(i.kind, i.kind), title=i.title,
                   description=i.description, tags=list(i.tags), rev_scheme=i.rev_scheme, cad_part_id=i.cad_part_id,
                   current_revision_id=i.current_revision_id, current_label=i.current_label,
                   latest_revision_id=i.latest_revision_id, latest_label=i.latest_label,
                   latest_status=i.latest_status, revision_count=i.revision_count, created_at=i.created_at,
                   updated_at=i.updated_at, href=f"/lines/{i.line_id}/engineering?item={i.id}",
                   revisions=None if revisions is None else [rev_out(r) for r in revisions])


def _row_of(data: dict[str, Any]) -> rfmea.FmeaRow:
    try:
        return rfmea.FmeaRow.model_validate(data or {})
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(x) for x in first.get("loc", ()))
        raise HTTPException(422, f"Invalid FMEA row at {where or 'row'}: {first.get('msg')}") from None


def fmea_out(f: Any, *, full: bool = False, history: Optional[list[Any]] = None) -> FmeaOut:
    rows_out = check = None
    if full:
        rows_ = [_row_of(r.data) for r in f.rows]
        rows_out = [FmeaRowOut(row=r, score=rfmea.score_row(r), issues=rfmea.check_row(r, f.type).issues,
                               source_pfmea_item_id=rec.source_pfmea_item_id) for r, rec in zip(rows_, f.rows)]
        check = rfmea.check_document(rows_, f.type)
    return FmeaOut(id=f.id, family_id=f.family_id, line_id=f.line_id, machine_id=f.machine_id,
                   machine_name=f.machine_name, type=f.type, type_label=rfmea.TYPE_LABEL[f.type],
                   item_label=rfmea.ITEM_LABEL[f.type], title=f.title, revision=f.revision, status=f.status,
                   change_note=f.change_note, approver_name=f.approver_name, released_at=f.released_at,
                   created_at=f.created_at, updated_at=f.updated_at, row_count=f.row_count, rows=rows_out, check=check,
                   history=None if history is None else [
                       FmeaHistoryOut(id=h.id, revision=h.revision, status=h.status, change_note=h.change_note,
                                      approver_name=h.approver_name, released_at=h.released_at,
                                      created_at=h.created_at) for h in history],
                   href=f"/lines/{f.line_id}/engineering/fmea/{f.id}", xlsx_path=f"/fmeas/{f.id}/export.xlsx")


def _row_records(repo: Any, items: list[FmeaRowIn]) -> list[Any]:
    out = []
    for x in items:
        r = _row_of(x.row)
        sc = rfmea.score_row(r)
        out.append(repo.FmeaRowIn(data=r.model_dump(mode="json"), severity=r.severity, occurrence=r.occurrence,
                                  detection=r.detection, rpn=sc.rpn, ap=sc.action_priority,
                                  source_pfmea_item_id=x.source_pfmea_item_id))
    return out


def doe_out(d: Any) -> DoeOut:
    analysis: dict[str, rdoe.Analysis] = {}
    errors: dict[str, str] = {}
    for k, v in (d.analysis or {}).items():
        if isinstance(v, dict) and "error" in v:
            errors[k] = str(v["error"])
        else:
            analysis[k] = rdoe.Analysis.model_validate(v)
    return DoeOut(id=d.id, line_id=d.line_id, machine_id=d.machine_id, machine_name=d.machine_name, title=d.title,
                  objective=d.objective, factors=[rdoe.Factor.model_validate(f) for f in d.factors],
                  responses=[ResponseDef.model_validate(r) for r in d.responses],
                  design=rdoe.Design.model_validate(d.design), results=d.results or {}, analysis=analysis,
                  analysis_errors=errors, status=d.status, created_at=d.created_at, updated_at=d.updated_at,
                  href=f"/lines/{d.line_id}/engineering/doe/{d.id}", runsheet_path=f"/does/{d.id}/runsheet.xlsx",
                  pdf_path=f"/does/{d.id}/summary.pdf",
                  process_href=f"/machines/{d.machine_id}/process" if d.machine_id else None)


def _cite_href(kind: str, id_: str, incident_id: Optional[str] = None) -> Optional[str]:
    """Where a cite opens. An 8D/A3 report lives under its incident (/incidents/{id}/report); with no incident
    known we give no link rather than a dead one."""
    if kind == "incident":
        return f"/incidents/{id_}"
    if kind == "report" and incident_id:
        return f"/incidents/{incident_id}/report"
    return None


def sug_out(x: Any) -> LibSuggestionOut:
    from ai.features.knowledge_suggest import LABEL

    cites = [CiteOut(kind=c.get("kind", "incident"), id=str(c.get("id", "")), label=str(c.get("label", ""))[:300],
                     href=_cite_href(c.get("kind", ""), str(c.get("id", "")), c.get("incident_id")))
             for c in x.cites if isinstance(c, dict) and c.get("kind") in ("incident", "report", "work_order", "answer")]
    return LibSuggestionOut(id=x.id, section=x.section, text=x.text, cites=cites, status=x.status,
                         accepted_text=x.accepted_text, model=x.model, label=LABEL, created_at=x.created_at,
                         decided_at=x.decided_at)


def sec_out(n: Any) -> LibSectionOut:
    return LibSectionOut(section=n.section, title=SECTIONS[n.section], body=n.body, version=n.version, note=n.note,
                      restored_from=n.restored_from, suggestion_id=n.suggestion_id, edited_by=n.edited_by,
                      edited_at=n.edited_at)


def _safe_name(v: str, limit: int = 80) -> str:
    v = re.sub(r"[^A-Za-z0-9._ -]+", "_", v).strip(" ._") or "file"
    return v[:limit]


# ---- layout -------------------------------------------------------------------------------------

@router.get("/library/layout", response_model=LibLayoutOut)
def layout(principal=Depends(require("plant:read"))) -> LibLayoutOut:
    fractions: dict[str, list[int]] = {}
    for k in range(1, rdoe.MAX_FACTORS + 1):
        fractions[str(k)] = [0] + sorted(p for (kk, p) in rdoe.GENERATORS if kk == k)
    return LibLayoutOut(kinds=[{"key": k, "label": v} for k, v in KINDS.items()], extensions=sorted(MEDIA_TYPES),
                     max_file_bytes=FILE_MAX_BYTES, sections=[{"key": k, "label": v} for k, v in SECTIONS.items()],
                     fmea_types=[{"key": k, "label": rfmea.TYPE_LABEL[k], "item_label": rfmea.ITEM_LABEL[k]}
                                 for k in rfmea.TYPES],
                     doe_max_factors=rdoe.MAX_FACTORS, doe_fractions=fractions, fmea_source=rfmea.SOURCE,
                     doe_source=rdoe.SOURCE)


# ---- library ------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/library", response_model=ItemList)
def list_library(line_id: UUID, kind: Optional[list[Kind]] = Query(default=None), machine_id: Optional[UUID] = None,
                 tag: Optional[str] = Query(default=None, max_length=40), q: Optional[str] = Query(default=None,
                                                                                                  max_length=100),
                 cursor: Optional[str] = None, limit: int = Query(100, ge=1, le=200),
                 principal=Depends(require("plant:read"))) -> ItemList:
    import store

    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        page = _repo().list_items(s, line_id, kind=kind, machine_id=machine_id, tag=tag, q=q, cursor=cursor,
                                  limit=limit)
    return ItemList(items=[item_out(i) for i in page.items], next_cursor=page.next_cursor)


def _check_file(filename: Optional[str], data: bytes) -> tuple[str, str]:
    ext = _ext(filename)
    if ext not in MEDIA_TYPES:
        raise HTTPException(415, f"Unsupported file type {ext or '(none)'}; allowed: {', '.join(sorted(MEDIA_TYPES))}")
    if not data:
        raise HTTPException(400, "The file is empty")
    if ext == ".pdf" and not data.startswith(b"%PDF"):
        raise HTTPException(415, "This is not a PDF file")
    return PurePath(filename or "file").name[:255], MEDIA_TYPES[ext]


def _put_file(data: bytes, filename: str, tenant: str) -> tuple[str, str]:
    ref = f"lib-{uuid.uuid4().hex}{_ext(filename)}"
    _documents().put(ref, tenant, data)
    return ref, hashlib.sha256(data).hexdigest()


def _uuid_field(v: Optional[str], name: str) -> Optional[UUID]:
    v = (v or "").strip()
    if not v:
        return None
    try:
        return UUID(v)
    except ValueError:
        raise HTTPException(422, f"{name} must be a UUID") from None


@router.post("/lines/{line_id}/library", response_model=ItemOut, status_code=201)
async def upload_item(line_id: UUID, request: Request, principal=Depends(require("plant:write"))) -> ItemOut:
    filename, data, fields = await read_upload(request, FILE_MAX_BYTES, fields=(
        "title", "kind", "tags", "machine_id", "description", "label", "rev_scheme", "change_note", "cad_part_id"))
    name, media = _check_file(filename, data)
    kind = (fields.get("kind") or "other").strip()
    if kind not in KINDS:
        raise HTTPException(422, f"kind must be one of {', '.join(KINDS)}")
    scheme = (fields.get("rev_scheme") or "letter").strip()
    if scheme not in ("letter", "number"):
        raise HTTPException(422, "rev_scheme must be letter or number")
    tags = [t for t in re.split(r"[,;]", fields.get("tags") or "") if t.strip()]
    machine_id = _uuid_field(fields.get("machine_id"), "machine_id")
    cad = _uuid_field(fields.get("cad_part_id"), "cad_part_id")
    title = (fields.get("title") or "").strip() or PurePath(name).stem
    repo = _repo()

    def work():
        ref, sha = _put_file(data, name, principal.tenant_id)
        with tenant_db(principal) as s:
            it = repo.create_item(s, repo.ItemIn(line_id=line_id, kind=kind, title=title[:300], machine_id=machine_id,
                                                 tags=tags, description=fields.get("description") or None,
                                                 rev_scheme=scheme, cad_part_id=cad))
            repo.add_revision(s, it.id, repo.RevisionIn(file_ref=ref, filename=name, media_type=media,
                                                        size_bytes=len(data), sha256=sha,
                                                        change_note=fields.get("change_note") or None,
                                                        label=fields.get("label") or None))
            return item_out(repo.get_item(s, it.id), repo.list_revisions(s, it.id))

    out = await run_in_threadpool(work)
    log.info("library_upload", extra={"event": "library_upload", "code": kind})
    return out


@router.get("/library/items/{item_id}", response_model=ItemOut)
def get_item(item_id: UUID, principal=Depends(require("plant:read"))) -> ItemOut:
    repo = _repo()
    with tenant_db(principal) as s:
        return item_out(repo.get_item(s, item_id), repo.list_revisions(s, item_id))


@router.patch("/library/items/{item_id}", response_model=ItemOut)
def patch_item(item_id: UUID, body: ItemPatch, principal=Depends(require("plant:write"))) -> ItemOut:
    repo = _repo()
    kw: dict[str, Any] = {"title": body.title, "kind": body.kind, "tags": body.tags}
    if body.description is not None:
        kw["description"] = body.description
    if body.unlink_machine:
        kw["machine_id"] = None
    elif body.machine_id is not None:
        kw["machine_id"] = body.machine_id
    with tenant_db(principal) as s:
        it = repo.update_item(s, item_id, **kw)
        return item_out(it, repo.list_revisions(s, item_id))


@router.post("/library/items/{item_id}/revisions", response_model=ItemOut, status_code=201)
async def upload_revision(item_id: UUID, request: Request, principal=Depends(require("plant:write"))) -> ItemOut:
    filename, data, fields = await read_upload(request, FILE_MAX_BYTES, fields=("change_note", "label"))
    name, media = _check_file(filename, data)
    if not (fields.get("change_note") or "").strip():
        raise HTTPException(422, "A new revision needs a change note: say what changed")
    repo = _repo()

    def work():
        with tenant_db(principal) as s:
            repo.get_item(s, item_id)
        ref, sha = _put_file(data, name, principal.tenant_id)
        with tenant_db(principal) as s:
            repo.add_revision(s, item_id, repo.RevisionIn(file_ref=ref, filename=name, media_type=media,
                                                          size_bytes=len(data), sha256=sha,
                                                          change_note=fields.get("change_note"),
                                                          label=fields.get("label") or None))
            return item_out(repo.get_item(s, item_id), repo.list_revisions(s, item_id))

    return await run_in_threadpool(work)


@router.post("/library/revisions/{revision_id}/release", response_model=ItemOut)
def release_revision(revision_id: UUID, body: ReleaseIn, principal=Depends(require("plant:write"))) -> ItemOut:
    _need_review(principal)
    repo = _repo()
    with tenant_db(principal) as s:
        r = repo.release_revision(s, revision_id, approver_name=body.approver_name)
        out = item_out(repo.get_item(s, r.item_id), repo.list_revisions(s, r.item_id))
    log.info("library_release", extra={"event": "library_release"})
    return out


@router.get("/library/revisions/{revision_id}/file", response_class=Response,
            responses={200: {"content": {"application/octet-stream": {}}}})
def download_revision(revision_id: UUID, inline: bool = False, principal=Depends(require("plant:read"))) -> Response:
    repo = _repo()
    with tenant_db(principal) as s:
        r = repo.get_revision(s, revision_id)
        it = repo.get_item(s, r.item_id)
    if not r.file_ref:
        raise HTTPException(404, "This revision has no file")
    data = _documents().get(r.file_ref, principal.tenant_id)
    media = r.media_type or "application/octet-stream"
    disp = "inline" if inline and media in PREVIEWABLE else "attachment"
    name = _safe_name(f"{it.title} rev {r.label}{_ext(r.filename)}")
    return Response(content=data, media_type=media,
                    headers={"Content-Disposition": f'{disp}; filename="{name}"', "Cache-Control": "private, max-age=300",
                             "X-Content-Type-Options": "nosniff"})


@router.get("/library/items/{item_id}/compare", response_model=LibCompareOut)
def compare(item_id: UUID, a: UUID, b: UUID, principal=Depends(require("plant:read"))) -> LibCompareOut:
    repo = _repo()
    with tenant_db(principal) as s:
        ra, rb = repo.get_revision(s, a), repo.get_revision(s, b)
    if ra.item_id != item_id or rb.item_id != item_id:
        raise HTTPException(422, "Both revisions must belong to this item")
    oa, ob = rev_out(ra), rev_out(rb)
    changes = []
    for f in ("label", "filename", "media_type", "size_bytes", "sha256", "status", "change_note", "approver_name",
              "released_at"):
        va, vb = getattr(oa, f), getattr(ob, f)
        if va != vb:
            changes.append(FieldChange(field=f, a=None if va is None else str(va), b=None if vb is None else str(vb)))
    return LibCompareOut(item_id=item_id, a=oa, b=ob, changes=changes, same_file=bool(ra.sha256) and ra.sha256 == rb.sha256,
                      side_by_side=oa.previewable and ob.previewable)


def _csv_cell(v: str) -> str:
    """A spreadsheet cannot run a cell of the index as a formula (brief 370)."""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


@router.get("/lines/{line_id}/library/export.zip", response_class=Response,
            responses={200: {"content": {"application/zip": {}}}})
def export_zip(line_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    import store

    with tenant_db(principal) as s:
        line = store.lines.get(s, line_id)
        got = _repo().line_export(s, line_id)
    docs = _documents()
    buf = io.BytesIO()
    index = io.StringIO()
    w = csv.writer(index)
    w.writerow(["kind", "title", "machine", "tags", "revision", "status", "approver", "released_at", "change_note",
                "filename", "sha256", "path_in_zip"])
    total = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for it, revs in got:
            current = next((r for r in revs if r.id == it.current_revision_id), revs[-1] if revs else None)
            for r in revs:
                path = ""
                if r is current and r.file_ref:
                    data = docs.get(r.file_ref, principal.tenant_id)
                    total += len(data)
                    if total > EXPORT_MAX_BYTES:
                        raise HTTPException(413, "The line library is larger than 500 MB: export by kind instead")
                    path = (f"{it.kind}/{_safe_name(it.title, 60)}-{str(it.id)[-6:]}/"
                            f"rev-{_safe_name(r.label, 20)}-{_safe_name(r.filename or 'file')}")
                    z.writestr(path, data)
                w.writerow([_csv_cell(x) for x in (
                    it.kind, it.title, it.machine_name or "", " ".join(it.tags), r.label, r.status,
                    r.approver_name or "", r.released_at.isoformat() if r.released_at else "",
                    r.change_note or "", r.filename or "", r.sha256 or "", path)])
            if not revs:
                w.writerow([it.kind, it.title, it.machine_name or "", " ".join(it.tags), "", "no revision", "", "", "",
                            "", "", ""])
        z.writestr("index.csv", index.getvalue())
    name = _safe_name(f"{line.name} engineering library") + ".zip"
    return Response(content=buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/lines/{line_id}/designs", response_model=DesignsOut)
def designs(line_id: UUID, principal=Depends(require("plant:read"))) -> DesignsOut:
    import store

    repo = _repo()
    cad_repo = _mod("cad_parts")
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        items = repo.list_items(s, line_id, kind=["design", "fixture"], limit=200).items
        parts: list[CadLinkOut] = []
        if cad_repo is not None:
            machines = store.machines.list(s, line_id=line_id, limit=200).items
            for m in machines:
                for p in cad_repo.list_parts(s, machine_id=m.id, limit=100).items:
                    linked = repo.find_by_cad_part(s, p.id)
                    parts.append(CadLinkOut(id=p.id, title=p.title, status=p.status, machine_id=m.id,
                                            href=f"/cad/{p.id}", library_item_id=linked.id if linked else None))
    return DesignsOut(items=[item_out(i) for i in items], cad_parts=parts)


@router.get("/machines/{machine_id}/library", response_model=ItemList)
def machine_library(machine_id: UUID, principal=Depends(require("plant:read"))) -> ItemList:
    import store

    with tenant_db(principal) as s:
        store.machines.get(s, machine_id)
        items = _repo().list_for_machine(s, machine_id)
    return ItemList(items=[item_out(i) for i in items])


# ---- FMEA ---------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/fmeas", response_model=FmeaList)
def list_fmeas(line_id: UUID, type: Optional[FmeaType] = None, cursor: Optional[str] = None,  # noqa: A002
               limit: int = Query(100, ge=1, le=200), principal=Depends(require("plant:read"))) -> FmeaList:
    import store

    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        page = _repo().list_fmeas(s, line_id, type=type, cursor=cursor, limit=limit)
    return FmeaList(items=[fmea_out(f) for f in page.items], next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/fmeas", response_model=FmeaOut, status_code=201)
def create_fmea(line_id: UUID, body: FmeaCreateIn, principal=Depends(require("plant:write"))) -> FmeaOut:
    repo = _repo()
    recs = _row_records(repo, body.rows)
    with tenant_db(principal) as s:
        f = repo.create_fmea(s, repo.FmeaIn(line_id=line_id, type=body.type, title=body.title,
                                            machine_id=body.machine_id), recs)
        return fmea_out(f, full=True, history=repo.fmea_family(s, f.id))


def _read_sheet(data: bytes) -> list[list[Any]]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - any parse failure is the user's file, not a server error
        raise HTTPException(415, "Not a readable XLSX workbook") from None
    try:
        best: list[list[Any]] = []
        for ws in wb.worksheets[:10]:
            table = [list(r) for r, _ in zip(ws.iter_rows(values_only=True), range(rfmea.MAX_ROWS + 50))]
            try:
                rfmea.rows_from_table(table, "pfmea")
                return table
            except rfmea.FmeaInputError:
                best = best or table
        return best
    finally:
        wb.close()


@router.post("/lines/{line_id}/fmeas/import", response_model=FmeaImportOut, status_code=201)
async def import_fmea(line_id: UUID, request: Request, principal=Depends(require("plant:write"))) -> FmeaImportOut:
    filename, data, fields = await read_upload(request, FMEA_XLSX_MAX_BYTES, fields=("type", "title", "machine_id"))
    if _ext(filename) != ".xlsx":
        raise HTTPException(415, "Import an .xlsx workbook")
    ftype = (fields.get("type") or "pfmea").strip()
    if ftype not in rfmea.TYPES:
        raise HTTPException(422, "type must be pfmea, dfmea or efmea")
    machine_id = _uuid_field(fields.get("machine_id"), "machine_id")
    table = await run_in_threadpool(_read_sheet, data)
    try:
        got = rfmea.rows_from_table(table, ftype)  # type: ignore[arg-type]
    except rfmea.FmeaInputError as e:
        raise HTTPException(422, e.message) from None
    repo = _repo()
    recs = _row_records(repo, [FmeaRowIn(row=r.model_dump()) for r in got.rows])
    title = (fields.get("title") or "").strip() or PurePath(filename or "FMEA").stem

    def work():
        with tenant_db(principal) as s:
            f = repo.create_fmea(s, repo.FmeaIn(line_id=line_id, type=ftype, title=title[:300], machine_id=machine_id),
                                 recs)
            return fmea_out(f, full=True, history=repo.fmea_family(s, f.id))

    out = await run_in_threadpool(work)
    return FmeaImportOut(fmea=out, header_row=got.header_row, imported=len(got.rows), skipped=got.skipped,
                         mapped=got.mapped, unmapped=got.unmapped, warnings=got.warnings)


@router.get("/fmeas/{fmea_id}", response_model=FmeaOut)
def get_fmea(fmea_id: UUID, principal=Depends(require("plant:read"))) -> FmeaOut:
    repo = _repo()
    with tenant_db(principal) as s:
        return fmea_out(repo.get_fmea(s, fmea_id), full=True, history=repo.fmea_family(s, fmea_id))


@router.put("/fmeas/{fmea_id}", response_model=FmeaOut)
def update_fmea(fmea_id: UUID, body: FmeaUpdateIn, principal=Depends(require("plant:write"))) -> FmeaOut:
    repo = _repo()
    recs = _row_records(repo, body.rows)
    with tenant_db(principal) as s:
        f = repo.replace_rows(s, fmea_id, recs, title=body.title)
        return fmea_out(f, full=True, history=repo.fmea_family(s, fmea_id))


@router.post("/fmeas/{fmea_id}/revisions", response_model=FmeaOut, status_code=201)
def new_fmea_revision(fmea_id: UUID, body: NewRevisionIn, principal=Depends(require("plant:write"))) -> FmeaOut:
    repo = _repo()
    with tenant_db(principal) as s:
        f = repo.new_fmea_revision(s, fmea_id, change_note=body.change_note)
        return fmea_out(f, full=True, history=repo.fmea_family(s, f.id))


@router.post("/fmeas/{fmea_id}/release", response_model=FmeaOut)
def release_fmea(fmea_id: UUID, body: ReleaseIn, principal=Depends(require("plant:write"))) -> FmeaOut:
    _need_review(principal)
    repo = _repo()
    with tenant_db(principal) as s:
        cur = repo.get_fmea(s, fmea_id)
        check = rfmea.check_document([_row_of(r.data) for r in cur.rows], cur.type)
        if not check.ok:
            blocking = [i for i in check.issues if i.blocking]
            msgs = "; ".join((f"row {i.row + 1}: " if i.row is not None else "") + i.message for i in blocking[:5])
            raise HTTPException(422, f"Not ready to release ({len(blocking)} issues): {msgs}")
        f = repo.release_fmea(s, fmea_id, approver_name=body.approver_name)
        return fmea_out(f, full=True, history=repo.fmea_family(s, fmea_id))


@router.get("/fmeas/{fmea_id}/export.xlsx", response_class=Response, responses={200: {"content": {XLSX: {}}}})
def export_fmea(fmea_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    with tenant_db(principal) as s:
        f = _repo().get_fmea(s, fmea_id)
    table = rfmea.xlsx_table([_row_of(r.data) for r in f.rows], f.type)
    wb = Workbook()
    ws = wb.active
    ws.title = f.type.upper()
    for row in table:
        ws.append(row)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(wrap_text=True, vertical="top")
    fills = {"H": "F8D7DA", "M": "FFF3CD", "L": "D1E7DD"}
    ap_col = table[0].index("AP") + 1
    for r in range(2, ws.max_row + 1):
        v = ws.cell(row=r, column=ap_col).value
        if v in fills:
            ws.cell(row=r, column=ap_col).fill = PatternFill("solid", fgColor=fills[v])
    for i, w in enumerate((24, 28, 28, 28, 5, 28, 26, 5, 26, 5, 7, 5, 30, 16, 12, 28), start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w
    meta = wb.create_sheet("Revision")
    for row in (["Title", f.title], ["Type", rfmea.TYPE_LABEL[f.type]], ["Revision", f.revision], ["Status", f.status],
                ["Approver", f.approver_name or ""], ["Released", f.released_at.isoformat() if f.released_at else ""],
                ["AP source", rfmea.SOURCE]):
        meta.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    name = _safe_name(f"{f.title} rev {f.revision}") + ".xlsx"
    return Response(content=buf.getvalue(), media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _pfmea_to_row(content: dict[str, Any]) -> rfmea.FmeaRow:
    c = content or {}

    def joined(v: Any) -> str:
        return "; ".join(str(x.get("text", "")) for x in v if isinstance(x, dict)) if isinstance(v, list) else ""

    acts = [a for a in c.get("actions") or [] if isinstance(a, dict) and a.get("status", "open") != "cancelled"]
    return rfmea.FmeaRow(item=str(c.get("process_step") or "")[:300], function=str(c.get("function") or "")[:1000],
                         failure_mode=str(c.get("failure_mode") or "")[:1000], effect=str(c.get("effect") or "")[:1000],
                         severity=c.get("severity"), cause=str(c.get("cause") or "")[:1000],
                         prevention_control=joined(c.get("prevention_controls"))[:1000],
                         occurrence=c.get("occurrence"), detection_control=joined(c.get("detection_controls"))[:1000],
                         detection=c.get("detection"), actions="; ".join(str(a.get("text", "")) for a in acts)[:1000],
                         owner="; ".join(str(a.get("owner", "")) for a in acts if a.get("owner"))[:200],
                         due=next((str(a["due_on"]) for a in acts if a.get("due_on")), ""),
                         justification=str(c.get("justification") or "")[:1000])


def _pfmea_items(s: Any, line_id: UUID) -> list[Any]:
    pm = _mod("pm_plans")
    if pm is None:
        return []
    out: list[Any] = []
    cursor = None
    for _ in range(5):
        page = pm.list_items(s, line_id, cursor=cursor, limit=200)
        out.extend(i for i in page.items if i.status in ("proposed", "draft"))
        cursor = page.next_cursor
        if not cursor:
            break
    return out


@router.get("/fmeas/{fmea_id}/suggestions", response_model=PfmeaSuggestionList)
def pfmea_suggestions(fmea_id: UUID, principal=Depends(require("plant:read"))) -> PfmeaSuggestionList:
    with tenant_db(principal) as s:
        f = _repo().get_fmea(s, fmea_id)
        items = _pfmea_items(s, f.line_id) if f.type == "pfmea" else []
    have = {r.source_pfmea_item_id for r in f.rows}
    out = []
    for i in items:
        try:
            row = _pfmea_to_row(i.content)
        except ValidationError:
            continue
        out.append(PfmeaSuggestionOut(pfmea_item_id=i.id, status=i.status, machine_name=i.machine_name,
                                      fault_code=i.fault_code, row=row, score=rfmea.score_row(row),
                                      already_added=i.id in have))
    return PfmeaSuggestionList(items=out)


@router.post("/fmeas/{fmea_id}/suggestions/{pfmea_item_id}/accept", response_model=FmeaOut)
def accept_pfmea_suggestion(fmea_id: UUID, pfmea_item_id: UUID,
                            principal=Depends(require("plant:write"))) -> FmeaOut:
    repo = _repo()
    with tenant_db(principal) as s:
        f = repo.get_fmea(s, fmea_id)
        if f.type != "pfmea":
            raise HTTPException(422, "Data-driven proposals are PFMEA rows")
        item = next((i for i in _pfmea_items(s, f.line_id) if i.id == pfmea_item_id), None)
        if item is None:
            raise HTTPException(404, "No such PFMEA proposal on this line")
        if any(r.source_pfmea_item_id == pfmea_item_id for r in f.rows):
            raise HTTPException(409, "This proposal is already in the FMEA")
        existing = [FmeaRowIn(row=r.data, source_pfmea_item_id=r.source_pfmea_item_id) for r in f.rows]
        existing.append(FmeaRowIn(row=_pfmea_to_row(item.content).model_dump(), source_pfmea_item_id=pfmea_item_id))
        f = repo.replace_rows(s, fmea_id, _row_records(repo, existing))
        return fmea_out(f, full=True, history=repo.fmea_family(s, fmea_id))


# ---- DOE ----------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/does", response_model=DoeList)
def list_does(line_id: UUID, cursor: Optional[str] = None, limit: int = Query(100, ge=1, le=200),
              principal=Depends(require("plant:read"))) -> DoeList:
    import store

    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        page = _repo().list_studies(s, line_id, cursor=cursor, limit=limit)
    return DoeList(items=[doe_out(d) for d in page.items], next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/does", response_model=DoeOut, status_code=201)
def create_doe(line_id: UUID, body: DoeCreateIn, principal=Depends(require("plant:write"))) -> DoeOut:
    names = [r.name.strip().casefold() for r in body.responses]
    if len(set(names)) != len(names):
        raise HTTPException(422, "Response names must be unique")
    for r in body.responses:
        if r.goal == "target" and r.target is None:
            raise HTTPException(422, f"Response {r.name!r}: a target goal needs the target value")
    seed = body.seed if body.seed is not None else int.from_bytes(uuid.uuid4().bytes[:4], "big") & 0x7FFFFFFF
    try:
        design = rdoe.make_design(body.factors, fraction=body.fraction, seed=seed)
    except rdoe.DoeInputError as e:
        raise HTTPException(422, e.message) from None
    repo = _repo()
    with tenant_db(principal) as s:
        d = repo.create_study(s, repo.DoeIn(line_id=line_id, machine_id=body.machine_id, title=body.title,
                                            objective=body.objective,
                                            factors=[f.model_dump(mode="json") for f in body.factors],
                                            responses=[r.model_dump(mode="json") for r in body.responses],
                                            design=design.model_dump(mode="json")))
    return doe_out(d)


@router.get("/does/{study_id}", response_model=DoeOut)
def get_doe(study_id: UUID, principal=Depends(require("plant:read"))) -> DoeOut:
    with tenant_db(principal) as s:
        return doe_out(_repo().get_study(s, study_id))


@router.put("/does/{study_id}/results", response_model=DoeOut)
def doe_results(study_id: UUID, body: DoeResultsIn, principal=Depends(require("plant:write"))) -> DoeOut:
    repo = _repo()
    with tenant_db(principal) as s:
        d = repo.get_study(s, study_id)
        design = rdoe.Design.model_validate(d.design)
        responses = [ResponseDef.model_validate(r) for r in d.responses]
        known = {r.name for r in responses}
        unknown = set(body.results) - known
        if unknown:
            raise HTTPException(422, f"Unknown response {sorted(unknown)[0]!r}")
        valid = {str(r.std_order) for r in design.runs}
        results: dict[str, dict[str, list[Optional[float]]]] = {}
        for name, by in body.results.items():
            bad = set(by) - valid
            if bad:
                raise HTTPException(422, f"Response {name!r}: no run with standard order {sorted(bad)[0]}")
            results[name] = {k: [v for v in vals] for k, vals in by.items()}
        analysis: dict[str, Any] = {}
        complete = 0
        for r in responses:
            data = {int(k): [v for v in vals if v is not None] for k, vals in results.get(r.name, {}).items()}
            if not any(data.values()):
                continue
            try:
                a = rdoe.analyse(design, data, goal=r.goal, target=r.target, alpha=body.alpha)
                analysis[r.name] = a.model_dump(mode="json")
                complete += 1
            except rdoe.DoeInputError as e:
                analysis[r.name] = {"error": e.message}
        status = "analysed" if complete == len(responses) else "running" if results else "designed"
        d = repo.save_results(s, study_id, results=results, analysis=analysis or None, status=status)
    return doe_out(d)


@router.get("/does/{study_id}/runsheet.xlsx", response_class=Response, responses={200: {"content": {XLSX: {}}}})
def doe_runsheet(study_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    with tenant_db(principal) as s:
        d = doe_out(_repo().get_study(s, study_id))
    wb = Workbook()
    ws = wb.active
    ws.title = "Run sheet"
    reps = max([len(v) for by in d.results.values() for v in by.values()] or [1])
    head = ["Run order", "Std order"] + [f"{f.name}{f' ({f.unit})' if f.unit else ''}" for f in d.factors]
    for r in d.responses:
        head += [f"{r.name}{f' ({r.unit})' if r.unit else ''} rep {i + 1}" for i in range(reps)]
    ws.append([d.title])
    ws.append([f"Design: 2^{len(d.factors)}{f'-{d.design.fraction}' if d.design.fraction else ''}, "
               f"{d.design.runs_count} runs, seed {d.design.seed}"
               + (f", resolution {d.design.resolution}" if d.design.resolution else "")])
    ws.append(head)
    for c in ws[3]:
        c.font = Font(bold=True)
    for run in sorted(d.design.runs, key=lambda r: r.run_order):
        row: list[Any] = [run.run_order, run.std_order] + [run.actual[f.name] for f in d.factors]
        for r in d.responses:
            vals = d.results.get(r.name, {}).get(str(run.std_order), [])
            row += [vals[i] if i < len(vals) else None for i in range(reps)]
        ws.append(row)
    coded = wb.create_sheet("Coded")
    coded.append(["Std order", "Run order"] + d.design.letters)
    for run in sorted(d.design.runs, key=lambda r: r.std_order):
        coded.append([run.std_order, run.run_order] + run.coded)
    buf = io.BytesIO()
    wb.save(buf)
    return Response(content=buf.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{_safe_name(d.title)} run sheet.xlsx"'})


def _pdf(title: str, blocks: list[tuple[str, Any]]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle
    from xml.sax.saxutils import escape

    st = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                            bottomMargin=15 * mm, title=title)
    flow: list[Any] = [Paragraph(escape(title), st["Title"])]
    for kind, val in blocks:
        if kind == "h":
            flow.append(Paragraph(escape(val), st["Heading2"]))
        elif kind == "p":
            for line in str(val).splitlines() or [""]:
                flow.append(Paragraph(escape(line) or "&nbsp;", st["BodyText"]))
        elif kind == "t":
            data = [[Paragraph(escape(str("" if c is None else c)), st["BodyText"]) for c in row] for row in val]
            t = LongTable(data, repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF1F5")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            flow.append(t)
        flow.append(Spacer(1, 3 * mm))
    doc.build(flow)
    return buf.getvalue()


@router.get("/does/{study_id}/summary.pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def doe_pdf(study_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        d = doe_out(_repo().get_study(s, study_id))
    des = d.design
    blocks: list[tuple[str, Any]] = [
        ("p", (d.objective or "") + (f"\nMachine: {d.machine_name}" if d.machine_name else "")),
        ("h", "Design"),
        ("p", f"2^{len(d.factors)}{f'-{des.fraction}' if des.fraction else ''} design, {des.runs_count} runs, "
              f"run order seed {des.seed}" + (f", resolution {des.resolution} ({', '.join(des.generators)})"
                                              if des.resolution else ", full factorial")),
        ("t", [["Factor", "Letter", "Low", "High", "Unit"]] + [[f.name, des.letters[i], f.low, f.high, f.unit]
                                                              for i, f in enumerate(d.factors)]),
    ]
    for r in d.responses:
        a = d.analysis.get(r.name)
        blocks.append(("h", f"Response: {r.name} ({r.goal}{f' {r.target:g}' if r.target is not None else ''})"))
        if a is None:
            blocks.append(("p", d.analysis_errors.get(r.name, "No results yet.")))
            continue
        blocks.append(("t", [["Term", "Effect", "Coefficient", "Sum of squares", "F / t", "p", "Significant",
                              "Aliases"]] +
                       [[e.label, f"{e.effect:.4g}", f"{e.coefficient:.4g}", f"{e.sum_sq:.4g}",
                         f"{e.f_value:.3g}" if e.f_value is not None else f"{e.t_value:.3g}" if e.t_value is not None
                         else "", f"{e.p_value:.4f}" if e.p_value is not None else "", "yes" if e.significant else "",
                         ", ".join(e.aliases)] for e in a.effects]))
        rec = a.recommended
        blocks.append(("p", "Recommended setting: " + ", ".join(f"{k} = {v:g}" for k, v in rec.actual.items())
                       + f"\n{rec.note}\nMethod: {a.method}; alpha {a.alpha}; " + " ".join(a.notes)))
    blocks.append(("p", f"Statistics: {rdoe.SOURCE}"))
    pdf = _pdf(f"DOE: {d.title}", blocks)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{_safe_name(d.title)} DOE summary.pdf"'})


# ---- machine knowledge --------------------------------------------------------------------------

def _knowledge(principal: Any, machine_id: UUID) -> KnowledgeOut:
    import store

    repo = _repo()
    with tenant_db(principal) as s:
        m = store.machines.get(s, machine_id)
        notes = repo.knowledge(s, machine_id)
        sugs = repo.list_suggestions(s, machine_id)
        docs = repo.list_for_machine(s, machine_id)
    mid = str(machine_id)
    return KnowledgeOut(machine_id=machine_id, machine_name=m.name, line_id=getattr(m, "line_id", None),
                        sections=[sec_out(n) for n in notes], suggestions=[sug_out(x) for x in sugs],
                        documents=[item_out(i) for i in docs],
                        links={"manuals": f"/machines/{mid}/manuals", "sops": (f"/lines/{m.line_id}/sops" if getattr(m, "line_id", None) else None),
                               "process": f"/machines/{mid}/process", "incidents": f"/machines/{mid}/incidents"},
                        md_path=f"/machines/{mid}/knowledge/export.md", pdf_path=f"/machines/{mid}/knowledge/export.pdf")


@router.get("/machines/{machine_id}/knowledge", response_model=KnowledgeOut)
def get_knowledge(machine_id: UUID, principal=Depends(require("plant:read"))) -> KnowledgeOut:
    return _knowledge(principal, machine_id)


@router.put("/machines/{machine_id}/knowledge/{section}", response_model=LibSectionOut)
def save_section(machine_id: UUID, section: Section, body: SectionIn,
                 principal=Depends(require("plant:write"))) -> LibSectionOut:
    with tenant_db(principal) as s:
        n = _repo().save_section(s, machine_id, section, body.body, base_version=body.base_version, note=body.note)
    return sec_out(n)


@router.get("/machines/{machine_id}/knowledge/{section}/history", response_model=list[LibSectionOut])
def section_history(machine_id: UUID, section: Section, principal=Depends(require("plant:read"))) -> list[LibSectionOut]:
    with tenant_db(principal) as s:
        return [sec_out(n) for n in _repo().section_history(s, machine_id, section)]


@router.post("/machines/{machine_id}/knowledge/{section}/restore", response_model=LibSectionOut)
def restore_section(machine_id: UUID, section: Section, body: RestoreIn,
                    principal=Depends(require("plant:write"))) -> LibSectionOut:
    with tenant_db(principal) as s:
        return sec_out(_repo().restore_section(s, machine_id, section, body.version))


def _cite(s: Any, kind: str, id_: str, label: str) -> dict:
    """A stored cite. Reports also keep their incident id so the cite can link to /incidents/{id}/report."""
    out = {"kind": kind, "id": id_, "label": label}
    if kind == "report":
        import store
        try:
            inc = getattr(store.problem_reports.get(s, UUID(id_)), "incident_id", None)
        except Exception:  # a report we cannot read gets no link, never an error
            inc = None
        if inc:
            out["incident_id"] = str(inc)
    return out


@router.post("/machines/{machine_id}/knowledge/suggest", response_model=LibSuggestOut)
def suggest_knowledge(machine_id: UUID, principal=Depends(require("plant:write")),
                      llm=Depends(get_knowledge_llm)) -> LibSuggestOut:
    import store
    from ai.features.knowledge_suggest import FEATURE, KnowledgeContext, Source, suggest_updates

    repo = _repo()
    since = datetime.now(timezone.utc) - timedelta(days=KNOWLEDGE_WINDOW_DAYS)
    with tenant_db(principal) as s:
        m = store.machines.get(s, machine_id)
        notes = repo.knowledge(s, machine_id)
        src = repo.knowledge_sources(s, machine_id, since=since)
        seen = repo.known_source_keys(s, machine_id)
    seen_parts = {p for k in seen for p in k.split("+")}
    sources = tuple(Source(key=f"{x.kind}:{x.id}", kind=x.kind, label=x.title, text=x.text) for x in src)
    if not principal.has_scope("ai:use"):
        return LibSuggestOut(ai_status="skipped", message="Missing scope ai:use: suggestions are off for this key",
                          created=[], dropped=[], sources_seen=len(sources))
    ctx = KnowledgeContext(machine=m.name, sections={n.section: n.body for n in notes}, sources=sources,
                           skip_keys=frozenset(seen_parts))
    t0 = time.monotonic()
    res = suggest_updates(llm, ctx)
    _log_usage(principal, FEATURE, res.model, res.usage, int((time.monotonic() - t0) * 1000))
    by_key = {x.key: x for x in sources}
    created = []
    if res.suggestions:
        with tenant_db(principal) as s:
            created = repo.add_suggestions(s, [repo.SuggestionIn(
                machine_id=machine_id, section=x.section, text=x.text, source_key=x.source_key, model=res.model,
                cites=[_cite(s, by_key[k].kind, k.split(":", 1)[1], by_key[k].label)
                       for k in x.source_keys]) for x in res.suggestions])
    log.info("knowledge_suggest", extra={"event": "knowledge_suggest", "code": res.ai_status})
    return LibSuggestOut(ai_status=res.ai_status, message=res.message, created=[sug_out(x) for x in created],
                      dropped=list(res.dropped), sources_seen=len(sources))


@router.post("/knowledge/suggestions/{suggestion_id}/decision", response_model=LibDecisionOut)
def decide(suggestion_id: UUID, body: DecisionIn, principal=Depends(require("plant:write"))) -> LibDecisionOut:
    with tenant_db(principal) as s:
        sug, note = _repo().decide_suggestion(s, suggestion_id, body.decision, text=body.text)
    return LibDecisionOut(suggestion=sug_out(sug), section=sec_out(note) if note else None)


def _markdown(k: KnowledgeOut) -> str:
    out = [f"# {k.machine_name}: knowledge", ""]
    for sec in k.sections:
        out.append(f"## {sec.title}")
        out.append("")
        out.append(sec.body.strip() or "_Nothing written yet._")
        if sec.version:
            out.append("")
            out.append(f"_Version {sec.version}, edited {sec.edited_at.strftime('%Y-%m-%d') if sec.edited_at else ''}_")
        out.append("")
    if k.documents:
        out.append("## Linked documents")
        out.append("")
        for d in k.documents:
            out.append(f"- {d.title} ({d.kind_label}, rev {d.current_label or d.latest_label or '-'})")
        out.append("")
    return "\n".join(out)


@router.get("/machines/{machine_id}/knowledge/export.md", response_class=Response,
            responses={200: {"content": {"text/markdown": {}}}})
def export_md(machine_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    k = _knowledge(principal, machine_id)
    return Response(content=_markdown(k).encode("utf-8"), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{_safe_name(k.machine_name)} knowledge.md"'})


@router.get("/machines/{machine_id}/knowledge/export.pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def export_knowledge_pdf(machine_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    k = _knowledge(principal, machine_id)
    blocks: list[tuple[str, Any]] = []
    for sec in k.sections:
        blocks.append(("h", sec.title))
        blocks.append(("p", sec.body.strip() or "Nothing written yet."))
    if k.documents:
        blocks.append(("h", "Linked documents"))
        blocks.append(("t", [["Title", "Kind", "Revision"]] + [[d.title, d.kind_label, d.current_label or
                                                                d.latest_label or "-"] for d in k.documents]))
    pdf = _pdf(f"{k.machine_name}: knowledge", blocks)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{_safe_name(k.machine_name)} knowledge.pdf"'})


FmeaOut.model_rebuild()

# Old names, kept for imports (OpenAPI uses the prefixed names).
CompareOut = LibCompareOut
DecisionOut = LibDecisionOut
LayoutOut = LibLayoutOut
SectionOut = LibSectionOut
SuggestOut = LibSuggestOut
SuggestionOut = LibSuggestionOut
