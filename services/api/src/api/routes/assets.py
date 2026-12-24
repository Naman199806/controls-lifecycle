"""Asset register import (brief 64): equipment-master exports of any vendor's machines.

POST /assets/preview                    detect format, first 20 rows, mapping, planned result (nothing stored)
POST /assets/import                     parse + map to plant/lines/machines + AI proposals; large files: job (202)
POST /assets/imports/{id}/normalize     (re)run AI normalisation on the import's unresolved rows
GET  /assets/imports/{id}               result summary of one import
GET  /assets/imports/{id}/machines      machines of one import
GET  /assets/unmatched                  imported machines whose manufacturer, model or category is unresolved
GET  /assets/proposals                  AI proposals waiting for a person (optionally low confidence only)
POST /assets/proposals/{id}/accept      a person accepts (and may correct) a proposal: applied to the machine

We never write to a CMMS. Mapping is deterministic (parser.assets). AI only proposes
(ai.features.asset_normalize): proposals sit in the review queue (extractions) until a person accepts;
reject goes through POST /review/{id}/reject. Every model call is logged in llm_call_log.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime
from pathlib import PurePath
from typing import Any, Literal, Optional, Union
from uuid import UUID

from ai.core.llm import LLMClient
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import db
from ..db import tenant_db
from ..deps import MAX_BYTES, get_llm_dep, read_upload, require
from ..schemas.review import ReviewItemOut, review_item_out
from .jobs import JobAccepted, _accept, _idem, _store_document

router = APIRouter(tags=["assets"])
log = logging.getLogger("api.assets")

JOB_KIND = "import_assets"
SYNC_MAX_BYTES = 1024 * 1024        # bigger uploads are imported by the worker
PREVIEW_ROWS = 20
MAX_REJECTED_SHOWN = 200
_EXTS = {".csv", ".txt", ".xlsx"}
_FIELDS = ("format", "column_map", "plant_id", "normalize", "device_rows")

Format = Literal["maximo", "sap_pm", "fiix", "maintainx", "generic"]
AiStatus = Literal["not_needed", "done", "partial", "skipped", "not_configured", "failed"]


# ---- schemas ------------------------------------------------------------------------------

class RejectedRowOut(BaseModel):
    row: int
    reason: str


class FormatOut(BaseModel):
    name: Format
    label: str


class PlannedRowOut(BaseModel):
    row: int
    external_id: str
    name: str
    line: Optional[str]
    manufacturer: Optional[str] = Field(description="Full vendor name when a fixed rule resolved it")
    model: Optional[str]
    category: str
    category_reason: str
    clean: bool = Field(description="Manufacturer, model and category resolved by fixed rules")
    review_reasons: list[str]


class DeviceRowOut(BaseModel):
    """A PLC or drive row: a part of a machine, if the person says so."""
    row: int
    external_id: str
    name: str
    location: Optional[str]
    model: Optional[str]
    suggested_parent: Optional[str] = Field(description="Asset id of a machine row in this file, when it says which")


class AssetPreviewOut(BaseModel):
    detected_format: Optional[Format] = Field(description="Format detected from headers; null means generic")
    format: Format
    needs_mapping: bool = Field(description="True when a column mapping must be supplied before importing")
    headers: list[str]
    column_map: dict[str, str] = Field(description="field -> header used (or suggested)")
    fields: list[str] = Field(description="Fields a column mapping may set")
    required_fields: list[str]
    rows: list[dict[str, Union[str, int]]] = Field(description="First 20 data rows as read, with row_number")
    total_rows: int
    valid_rows: int
    rejected: list[RejectedRowOut]
    clean_rows: int = 0
    needs_review_rows: int = 0
    lines: list[str] = Field(default_factory=list, description="Line names the import would use")
    categories: dict[str, int] = Field(default_factory=dict, description="category -> planned machine count")
    planned: list[PlannedRowOut] = Field(default_factory=list, description="Plan for the first 20 valid rows")
    formats: list[FormatOut]
    device_rows: list[DeviceRowOut] = Field(default_factory=list, description="Every PLC and drive row of the file")
    machine_rows: list[list[str]] = Field(default_factory=list,
                                          description="[asset id, name, line] of every row that is not a PLC or drive")


class AssetImportOut(BaseModel):
    id: UUID
    filename: str
    format: Format
    plant_id: Optional[UUID]
    total_rows: int
    imported_rows: int
    rejected_rows: int
    machines_created: int
    machines_updated: int
    lines_created: int
    clean_rows: int
    needs_review_rows: int
    proposals: int = Field(description="AI proposals waiting in the review queue from this import")
    ai_status: AiStatus
    rejected: list[RejectedRowOut]
    created_at: Optional[datetime] = None
    devices_added: int = Field(default=0, description="PLC and drive rows added as devices of a machine")


class AssetMachineOut(BaseModel):
    id: UUID
    name: str
    line_id: UUID
    line_name: Optional[str]
    external_id: Optional[str]
    source_format: Optional[str]
    source_row: Optional[int] = Field(description="Provenance: 1-based line in the imported file")
    manufacturer: Optional[str]
    model: Optional[str]
    serial_number: Optional[str]
    category: str
    criticality: Optional[int]
    install_year: Optional[int]
    location: Optional[str]
    parent_machine_id: Optional[UUID]
    import_id: Optional[UUID]


class AssetMachinePage(BaseModel):
    items: list[AssetMachineOut]
    next_cursor: Optional[str] = None


class AssetProposalPage(BaseModel):
    items: list[ReviewItemOut]
    next_cursor: Optional[str] = None


class AcceptIn(BaseModel):
    """Optional corrections by the person accepting. Omitted fields keep the proposal's value."""
    manufacturer: Optional[str] = Field(default=None, max_length=200)
    model: Optional[str] = Field(default=None, max_length=200)
    category: Optional[str] = Field(default=None, max_length=40)


class AcceptOut(BaseModel):
    machine: AssetMachineOut
    proposal: ReviewItemOut


def _import_out(i: Any) -> AssetImportOut:
    return AssetImportOut(
        id=i.id, filename=i.filename, format=i.format, plant_id=i.plant_id, total_rows=i.total_rows,
        imported_rows=i.imported_rows, rejected_rows=i.rejected_rows, machines_created=i.machines_created,
        machines_updated=i.machines_updated, lines_created=i.lines_created, clean_rows=i.clean_rows,
        needs_review_rows=i.needs_review_rows, proposals=i.proposals, ai_status=i.ai_status,
        rejected=[RejectedRowOut(row=r["row"], reason=r["reason"]) for r in i.rejected[:MAX_REJECTED_SHOWN]],
        created_at=i.created_at)


def _machine_out(m: Any) -> AssetMachineOut:
    return AssetMachineOut(
        id=m.id, name=m.name, line_id=m.line_id, line_name=m.line_name, external_id=m.external_id,
        source_format=m.source_format, source_row=m.source_row, manufacturer=m.oem, model=m.model,
        serial_number=m.serial_number, category=m.category, criticality=m.criticality,
        install_year=m.commissioned_year, location=m.location, parent_machine_id=m.parent_machine_id,
        import_id=m.import_id)


# ---- upload options -----------------------------------------------------------------------

def _options(filename: str, fields: dict[str, str]) -> dict[str, Any]:
    if PurePath(filename or "").suffix.lower() not in _EXTS:
        raise HTTPException(415, "Asset registers must be a .csv or .xlsx export")
    from parser.assets import PROFILES

    fmt = (fields.get("format") or "").strip() or None
    if fmt == "auto":
        fmt = None
    if fmt is not None and fmt not in PROFILES:
        raise HTTPException(422, f"format must be one of {sorted(PROFILES)} or auto")
    column_map = None
    if fields.get("column_map"):
        try:
            column_map = json.loads(fields["column_map"])
        except json.JSONDecodeError:
            raise HTTPException(422, "column_map must be a JSON object of field -> header") from None
        if not isinstance(column_map, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in column_map.items()):
            raise HTTPException(422, "column_map must be a JSON object of field -> header")
        column_map = {k: v for k, v in column_map.items() if v}
    return {"format": fmt, "column_map": column_map or None}


def _plant_id(fields: dict[str, str]) -> Optional[UUID]:
    raw = (fields.get("plant_id") or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError:
        raise HTTPException(422, "plant_id must be a UUID") from None


def _device_rows(fields: dict[str, str]) -> Optional[dict[str, str]]:
    raw = fields.get("device_rows")
    if not raw:
        return None
    try:
        got = json.loads(raw)
    except json.JSONDecodeError:
        got = None
    if not isinstance(got, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in got.items()):
        raise HTTPException(422, "device_rows must be a JSON object of asset id -> machine")
    return got


def _flag(fields: dict[str, str], name: str, default: bool) -> bool:
    raw = (fields.get(name) or "").strip().lower()
    return default if not raw else raw in ("1", "true", "yes", "on")


def optional_llm(request: Request) -> Optional[LLMClient]:
    """The configured LLM, or None (import still works; rows stay unmatched for a person).

    Resolves ``get_llm_dep`` through the app's dependency overrides so tests can inject FakeLLM."""
    provider = request.app.dependency_overrides.get(get_llm_dep, get_llm_dep)
    try:
        return provider()
    except HTTPException:
        return None


# ---- preview ------------------------------------------------------------------------------

@router.post("/assets/preview", response_model=AssetPreviewOut)
async def preview_assets(request: Request, principal=Depends(require("ingest:write"))) -> AssetPreviewOut:
    filename, data, fields = await read_upload(request, MAX_BYTES, fields=_FIELDS)
    opts = _options(filename, fields)
    return await run_in_threadpool(_preview, data, opts)


def _preview(data: bytes, opts: dict[str, Any]) -> AssetPreviewOut:
    from parser.assets import (
        GENERIC_FIELDS, PROFILES, REQUIRED_FIELDS, AssetParseError, detect_format, device_rows, import_assets,
        plan_assets, preview_assets, suggest_mapping,
    )

    headers, rows = preview_assets(data, PREVIEW_ROWS)
    detected = detect_format(headers)
    formats = [FormatOut(name=p.name, label=p.label) for p in PROFILES.values()]
    base = dict(detected_format=detected, headers=headers, fields=list(GENERIC_FIELDS),
                required_fields=list(REQUIRED_FIELDS), rows=rows, formats=formats)
    try:
        r = import_assets(data, **opts)
    except AssetParseError as e:
        if "headers" not in e.details or "max_rows" in e.details:
            raise
        # Not importable yet: the mapping editor fills in what is missing.
        return AssetPreviewOut(**base, format=opts["format"] or detected or "generic", needs_mapping=True,
                               column_map=opts["column_map"] or suggest_mapping(headers), total_rows=0,
                               valid_rows=0, rejected=[])
    plans = plan_assets(r.assets)
    parts = device_rows(r.assets)
    part_ids = {d.external_id for d in parts}
    return AssetPreviewOut(
        device_rows=[DeviceRowOut(row=d.row, external_id=d.external_id, name=d.name, location=d.location,
                                  model=d.model, suggested_parent=d.suggested_parent) for d in parts],
        machine_rows=[[p.row.external_id, p.name, p.line_name or ""] for p in plans
                      if p.row.external_id not in part_ids][:MAX_REJECTED_SHOWN],
        **base, format=r.format, needs_mapping=False, column_map=r.column_map, total_rows=r.total_rows,
        valid_rows=len(r.assets),
        rejected=[RejectedRowOut(row=x.row_number, reason=x.reason) for x in r.rejected[:MAX_REJECTED_SHOWN]],
        clean_rows=sum(p.clean for p in plans), needs_review_rows=sum(not p.clean for p in plans),
        lines=sorted({p.line_name or "Unassigned assets" for p in plans}),
        categories=dict(sorted(Counter(p.category for p in plans).items())),
        planned=[PlannedRowOut(row=p.row.source_row, external_id=p.row.external_id, name=p.name, line=p.line_name,
                               manufacturer=p.manufacturer, model=p.model, category=p.category,
                               category_reason=p.category_reason, clean=p.clean,
                               review_reasons=list(p.review_reasons)) for p in plans[:PREVIEW_ROWS]])


# ---- import -------------------------------------------------------------------------------

@router.post("/assets/import", response_model=AssetImportOut,
             responses={202: {"model": JobAccepted, "description": "Large file: imported by a background job"}})
async def import_assets(request: Request, idempotency_key: Optional[str] = Header(default=None),
                        principal=Depends(require("ingest:write")),
                        llm: Optional[LLMClient] = Depends(optional_llm)):
    idem = _idem(idempotency_key)
    filename, data, fields = await read_upload(request, MAX_BYTES, fields=_FIELDS)
    opts = _options(filename, fields)
    plant_id = _plant_id(fields)
    on = _device_rows(fields)
    if len(data) > SYNC_MAX_BYTES:
        ref = await run_in_threadpool(_store_document, data, filename, principal.tenant_id)
        params = {"document_ref": ref, "filename": filename, "user_id": principal.user_id,
                  "plant_id": str(plant_id) if plant_id else None, "device_rows": on, **opts}
        accepted = await _accept(JOB_KIND, params, idem, principal.tenant_id)
        return JSONResponse(status_code=202, content=accepted.model_dump())
    normalize = _flag(fields, "normalize", True)
    return await run_in_threadpool(_import_sync, principal, data, filename, opts, plant_id,
                                   llm if normalize and principal.has_scope("ai:use") else None, normalize, on)


def _import_sync(principal, data: bytes, filename: str, opts: dict[str, Any], plant_id: Optional[UUID],
                 llm: Optional[LLMClient], normalize: bool,
                 on: Optional[dict[str, str]] = None) -> AssetImportOut:
    from parser.assets import import_assets as parse
    from store import assets

    result = parse(data, **opts)  # parse errors -> 422 before a session opens
    with tenant_db(principal) as s:
        saved = assets.save_import(s, PurePath(filename).name, result, plant_id=plant_id, **({"devices": on} if on else {}))
    if not saved.needs_ai or not normalize:
        out = _import_out(saved.import_)
    else:
        out = _normalize(principal, saved.import_.id, llm)
    out.devices_added = saved.devices_added
    return out


@router.post("/assets/imports/{import_id}/normalize", response_model=AssetImportOut)
def normalize_import(import_id: UUID, principal=Depends(require("ingest:write")),
                     llm: Optional[LLMClient] = Depends(optional_llm)) -> AssetImportOut:
    return _normalize(principal, import_id, llm if principal.has_scope("ai:use") else None)


def _normalize(principal, import_id: UUID, llm: Optional[LLMClient]) -> AssetImportOut:
    """AI proposals for the import's unresolved rows (capped). Never holds a DB transaction open
    across model calls. Provider trouble degrades to 'failed'/'not_configured'; the import stands."""
    from ai.features.asset_normalize import MAX_ITEMS, AssetText, normalize_assets
    from store import assets

    with tenant_db(principal) as s:
        imp = assets.get_import(s, import_id)
        todo = assets.needs_review(s, import_id, limit=MAX_ITEMS + 1)
    if not todo:
        return _import_out(imp)
    if llm is None:
        with tenant_db(principal) as s:
            assets.set_ai_status(s, import_id, "not_configured")
            return _import_out(assets.get_import(s, import_id))
    by_key = {t.external_id: t for t in todo}
    try:
        res = normalize_assets(llm, [AssetText(t.external_id, t.text) for t in todo], max_items=MAX_ITEMS)
    except Exception as exc:  # provider outage etc.: never break the import
        log.warning("asset_normalize failed", extra={"event": "asset_normalize_failed",
                                                     "code": getattr(exc, "code", type(exc).__name__)})
        with tenant_db(principal) as s:
            assets.set_ai_status(s, import_id, "failed")
            return _import_out(assets.get_import(s, import_id))
    _log_llm_calls(principal.tenant_id, res.calls)
    status = "done"
    if res.skipped or res.failed or res.unanswered or len(todo) > MAX_ITEMS:
        status = "partial" if res.proposals else "failed"
    model = res.calls[-1].model if res.calls else None
    with tenant_db(principal) as s:
        assets.record_proposals(s, import_id, [
            assets.ProposalIn(machine_id=by_key[p.key].machine_id, external_id=p.key,
                              source_row=by_key[p.key].source_row, payload=p.payload(), confidence=p.confidence,
                              evidence=p.evidence)
            for p in res.proposals], model=model, ai_status=status)
        return _import_out(assets.get_import(s, import_id))


def _log_llm_calls(tenant_id: str, calls: list) -> None:
    """One llm_call_log row per model call (usage and cost only, never prompt or reply text)."""
    if not calls:
        return
    import store

    from ..core.telemetry import record_llm_call

    rows = []
    for c in calls:
        cost = None
        try:
            from ai.core.llm import Usage
            from ai.evals import estimate_cost
            cost = estimate_cost(Usage(c.input_tokens, c.output_tokens), c.model)
        except Exception:  # pricing is best effort
            cost = None
        record_llm_call(c.feature, c.model, None, cost)
        rows.append((c, cost or 0.0))
    try:
        with store.service_session(db.get_engine()) as svc:
            for c, cost in rows:
                store.llm_call_log.record(svc, tenant_id=UUID(str(tenant_id)), feature=c.feature, model=c.model,
                                          input_tokens=c.input_tokens, output_tokens=c.output_tokens,
                                          latency_ms=c.latency_ms, cost_usd=cost)
    except Exception as exc:  # the proposals still count; usage logging must not fail the import
        log.warning("llm_call_log write failed", extra={"event": "llm_call_log_failed",
                                                        "code": getattr(exc, "code", type(exc).__name__)})


# ---- read ---------------------------------------------------------------------------------

@router.get("/assets/imports/{import_id}", response_model=AssetImportOut)
def get_asset_import(import_id: UUID, principal=Depends(require("plant:read"))) -> AssetImportOut:
    from store import assets

    with tenant_db(principal) as s:
        return _import_out(assets.get_import(s, import_id))


@router.get("/assets/imports/{import_id}/machines", response_model=AssetMachinePage)
def list_import_machines(import_id: UUID, cursor: Optional[str] = None, limit: int = Query(default=50, ge=1, le=500),
                         principal=Depends(require("plant:read"))) -> AssetMachinePage:
    from store import assets

    with tenant_db(principal) as s:
        page = assets.list_machines(s, import_id, cursor, limit)
        return AssetMachinePage(items=[_machine_out(m) for m in page.items], next_cursor=page.next_cursor)


@router.get("/assets/unmatched", response_model=AssetMachinePage)
def list_unmatched_assets(import_id: Optional[UUID] = None, cursor: Optional[str] = None,
                          limit: int = Query(default=50, ge=1, le=500),
                          principal=Depends(require("plant:read"))) -> AssetMachinePage:
    from store import assets

    with tenant_db(principal) as s:
        page = assets.list_unmatched(s, import_id, cursor, limit)
        return AssetMachinePage(items=[_machine_out(m) for m in page.items], next_cursor=page.next_cursor)


@router.get("/assets/proposals", response_model=AssetProposalPage)
def list_asset_proposals(import_id: Optional[UUID] = None,
                         max_confidence: Optional[float] = Query(default=None, ge=0, le=1),
                         cursor: Optional[str] = None, limit: int = Query(default=50, ge=1, le=500),
                         principal=Depends(require("plant:read"))) -> AssetProposalPage:
    from store import assets

    with tenant_db(principal) as s:
        page = assets.list_proposals(s, import_id, max_confidence=max_confidence, cursor=cursor, limit=limit)
        return AssetProposalPage(items=[review_item_out(x) for x in page.items], next_cursor=page.next_cursor)


@router.post("/assets/proposals/{extraction_id}/accept", response_model=AcceptOut)
def accept_asset_proposal(extraction_id: UUID, body: Optional[AcceptIn] = None,
                          principal=Depends(require("plant:write"))) -> AcceptOut:
    from store import assets

    body = body or AcceptIn()
    with tenant_db(principal) as s:
        machine, done = assets.accept_proposal(s, extraction_id, UUID(str(principal.user_id)),
                                               manufacturer=body.manufacturer, model=body.model,
                                               category=body.category)
        return AcceptOut(machine=_machine_out(machine), proposal=review_item_out(done))


__all__ = ["JOB_KIND", "SYNC_MAX_BYTES", "router"]
