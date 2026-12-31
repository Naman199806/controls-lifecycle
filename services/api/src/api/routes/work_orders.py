"""CMMS work-order import (read-only copies of Maximo / SAP PM / Fiix / generic CSV exports).

POST /work-orders/preview         detect format, first 20 rows, column mapping (nothing stored)
POST /work-orders/import          parse + match + store; large files go to a background job (202)
GET  /work-orders/imports/{id}    result summary of one import
GET  /machines/{id}/work-orders   failure history of a machine
GET  /devices/{id}/work-orders    failure history of a device
GET  /work-orders/unmatched       rows that matched no machine or device, for review
PUT  /work-orders/{id}/match      a person attaches a work order to a machine and/or device

We never write to a CMMS. Matching is deterministic (parser.workorders); no LLM.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import PurePath
from typing import Any, Literal, Optional, Union
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import MAX_BYTES, read_upload, require
from ..reading_choice import ReadingOut, csv_headers, decimal_field, format_key, keep, readings_out, with_kept
from .jobs import JobAccepted, _accept, _idem, _store_document

router = APIRouter(tags=["work-orders"])

JOB_KIND = "import_work_orders"
SYNC_MAX_BYTES = 1024 * 1024        # bigger uploads are imported by the worker
PREVIEW_ROWS = 20
MAX_REJECTED_SHOWN = 200
_EXTS = {".csv", ".txt"}
_FIELDS = ("format", "column_map", "day_first", "decimal")

Format = Literal["maximo", "sap_pm", "fiix", "maintainx", "generic"]


# ---- schemas ------------------------------------------------------------------------------

class RejectedRowOut(BaseModel):
    row: int
    reason: str


class FormatOut(BaseModel):
    name: Format
    label: str


class PreviewOut(BaseModel):
    readings: list[ReadingOut] = Field(default_factory=list, description="Columns that could be read both ways")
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
    formats: list[FormatOut]


class ImportOut(BaseModel):
    id: UUID
    filename: str
    format: Format
    total_rows: int
    imported_rows: int
    rejected_rows: int
    matched_rows: int
    unmatched_rows: int
    rejected: list[RejectedRowOut]
    created_at: Optional[datetime] = None


class WorkOrderOut(BaseModel):
    id: UUID
    external_id: str
    opened_at: datetime
    closed_at: Optional[datetime]
    asset_ref: Optional[str]
    part_ref: Optional[str]
    raw_part_ref: Optional[str]
    description: Optional[str]
    failure_code: Optional[str]
    downtime_minutes: Optional[int]
    type: Literal["corrective", "preventive", "inspection", "other"]
    is_failure: bool
    machine_id: Optional[UUID]
    device_id: Optional[UUID]
    match_status: Literal["matched", "unmatched", "manual"]
    match_method: Optional[str]
    match_reason: Optional[str]
    source_file: Optional[str] = Field(description="Provenance: the imported file this row came from")
    source_format: Optional[str]
    source_row: Optional[int] = Field(description="Provenance: 1-based line in that file (header is 1)")


class WorkOrderPage(BaseModel):
    items: list[WorkOrderOut]
    next_cursor: Optional[str] = None


class MatchIn(BaseModel):
    machine_id: Optional[UUID] = None
    device_id: Optional[UUID] = None


def _wo_out(w: Any) -> WorkOrderOut:
    return WorkOrderOut(
        id=w.id, external_id=w.external_id, opened_at=w.opened_at, closed_at=w.closed_at,
        asset_ref=w.asset_ref, part_ref=w.part_ref, raw_part_ref=w.raw_part_ref, description=w.description,
        failure_code=w.failure_code, downtime_minutes=w.downtime_minutes, type=w.type, is_failure=w.is_failure,
        machine_id=w.machine_id, device_id=w.device_id, match_status=w.match_status,
        match_method=w.match_method, match_reason=w.match_reason, source_file=w.source_file,
        source_format=w.source_format, source_row=w.source_row)


def _page_out(page: Any) -> WorkOrderPage:
    return WorkOrderPage(items=[_wo_out(w) for w in page.items], next_cursor=page.next_cursor)


def _import_out(i: Any) -> ImportOut:
    return ImportOut(
        id=i.id, filename=i.filename, format=i.format, total_rows=i.total_rows, imported_rows=i.imported_rows,
        rejected_rows=i.rejected_rows, matched_rows=i.matched_rows,
        unmatched_rows=max(i.imported_rows - i.matched_rows, 0),
        rejected=[RejectedRowOut(row=r["row"], reason=r["reason"]) for r in i.rejected[:MAX_REJECTED_SHOWN]],
        created_at=i.created_at)


# ---- upload options -----------------------------------------------------------------------

def _options(filename: str, fields: dict[str, str]) -> dict[str, Any]:
    if PurePath(filename or "").suffix.lower() not in _EXTS:
        raise HTTPException(415, "Work orders must be a .csv export")
    from parser.workorders import PROFILES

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
    day_first = None
    if fields.get("day_first"):
        day_first = fields["day_first"].strip().lower() in ("1", "true", "yes", "on")
    return {"format": fmt, "column_map": column_map or None, "day_first": day_first, "decimal": decimal_field(fields)}


# ---- routes -------------------------------------------------------------------------------

@router.post("/work-orders/preview", response_model=PreviewOut)
async def preview_work_orders(request: Request, principal=Depends(require("ingest:write"))) -> PreviewOut:
    filename, data, fields = await read_upload(request, MAX_BYTES, fields=_FIELDS)
    opts = _options(filename, fields)
    return await run_in_threadpool(_preview_kept, principal, data, opts)


def _key(data: bytes) -> str:
    return format_key("work_orders", csv_headers(data))


def _preview_kept(principal, data: bytes, opts: dict[str, Any]) -> PreviewOut:
    return _preview(data, with_kept(principal, _key(data), opts))


def _preview(data: bytes, opts: dict[str, Any]) -> PreviewOut:
    from parser.workorders import (
        GENERIC_FIELDS, PROFILES, WorkOrderParseError, detect_format, import_work_orders_csv, preview_csv,
    )

    headers, rows = preview_csv(data, PREVIEW_ROWS)
    detected = detect_format(headers)
    formats = [FormatOut(name=p.name, label=p.label) for p in PROFILES.values()]
    base = dict(detected_format=detected, headers=headers, fields=list(GENERIC_FIELDS),
                required_fields=["external_id", "opened_at"], rows=rows, formats=formats)
    try:
        r = import_work_orders_csv(data, **opts)
    except WorkOrderParseError as e:
        if e.code != "PARSER_WORKORDERS_INVALID" or "headers" not in e.details:
            raise
        # Not importable yet: the mapping editor fills in what is missing.
        return PreviewOut(**base, format=opts["format"] or detected or "generic", needs_mapping=True,
                          column_map=opts["column_map"] or {}, total_rows=0, valid_rows=0, rejected=[])
    return PreviewOut(**base, format=r.format, needs_mapping=False, column_map=r.column_map,
                      total_rows=r.total_rows, valid_rows=len(r.orders), readings=readings_out(r.readings),
                      rejected=[RejectedRowOut(row=x.row_number, reason=x.reason)
                                for x in r.rejected[:MAX_REJECTED_SHOWN]])


@router.post("/work-orders/import", response_model=ImportOut,
             responses={202: {"model": JobAccepted, "description": "Large file: imported by a background job"}})
async def import_work_orders(request: Request, idempotency_key: Optional[str] = Header(default=None),
                             principal=Depends(require("ingest:write"))):
    idem = _idem(idempotency_key)
    filename, data, fields = await read_upload(request, MAX_BYTES, fields=_FIELDS)
    opts = _options(filename, fields)
    asked, opts = opts, await run_in_threadpool(with_kept, principal, _key(data), opts)
    if len(data) > SYNC_MAX_BYTES:
        await run_in_threadpool(_keep, principal, _key(data), asked)
        ref = await run_in_threadpool(_store_document, data, filename, principal.tenant_id)
        params = {"document_ref": ref, "filename": filename, "user_id": principal.user_id, **opts}
        accepted = await _accept(JOB_KIND, params, idem, principal.tenant_id)
        return JSONResponse(status_code=202, content=accepted.model_dump())
    return await run_in_threadpool(_import_sync, principal, data, filename, opts, asked)


def _keep(principal, key: str, asked: dict[str, Any]) -> None:
    with tenant_db(principal) as s:
        keep(s, key, asked)


def _import_sync(principal, data: bytes, filename: str, opts: dict[str, Any], asked: dict[str, Any]) -> ImportOut:
    from parser.workorders import import_work_orders_csv
    from store import work_orders

    result = import_work_orders_csv(data, **opts)  # parse errors -> 422 before a session opens
    with tenant_db(principal) as s:
        keep(s, _key(data), asked)
        return _import_out(work_orders.save_import(s, PurePath(filename).name, result))


@router.get("/work-orders/imports/{import_id}", response_model=ImportOut)
def get_work_order_import(import_id: UUID, principal=Depends(require("plant:read"))) -> ImportOut:
    from store import work_orders

    with tenant_db(principal) as s:
        return _import_out(work_orders.get_import(s, import_id))


@router.get("/machines/{machine_id}/work-orders", response_model=WorkOrderPage)
def list_machine_work_orders(machine_id: UUID, cursor: Optional[str] = None,
                             limit: int = Query(default=50, ge=1, le=500),
                             principal=Depends(require("plant:read"))) -> WorkOrderPage:
    from store import work_orders

    with tenant_db(principal) as s:
        return _page_out(work_orders.list_by_machine(s, machine_id, cursor, limit))


@router.get("/devices/{device_id}/work-orders", response_model=WorkOrderPage)
def list_device_work_orders(device_id: UUID, cursor: Optional[str] = None,
                            limit: int = Query(default=50, ge=1, le=500),
                            principal=Depends(require("plant:read"))) -> WorkOrderPage:
    from store import work_orders

    with tenant_db(principal) as s:
        return _page_out(work_orders.list_by_device(s, device_id, cursor, limit))


@router.get("/work-orders/unmatched", response_model=WorkOrderPage)
def list_unmatched_work_orders(cursor: Optional[str] = None, limit: int = Query(default=50, ge=1, le=500),
                               principal=Depends(require("plant:read"))) -> WorkOrderPage:
    from store import work_orders

    with tenant_db(principal) as s:
        return _page_out(work_orders.list_unmatched(s, cursor, limit))


@router.put("/work-orders/{work_order_id}/match", response_model=WorkOrderOut)
def match_work_order(work_order_id: UUID, body: MatchIn,
                     principal=Depends(require("plant:write"))) -> WorkOrderOut:
    from store import work_orders

    if body.machine_id is None and body.device_id is None:
        raise HTTPException(422, "give a machine_id or a device_id")
    with tenant_db(principal) as s:
        return _wo_out(work_orders.set_match(s, work_order_id, machine_id=body.machine_id,
                                             device_id=body.device_id))


__all__ = ["JOB_KIND", "SYNC_MAX_BYTES", "router"]
