"""Stops found in work orders (brief 149): a stop list for plants with no stop log.

POST /derived-stops/find      upload a CMMS work-order export; the rules find the breakdowns, time them, merge
                              overlaps, and return every order with its decision and reasons (nothing stored)
POST /derived-stops/confirm   the same export plus the person's exclusions: the confirmed list in the stop-log
                              shape the impact rule takes, with the method note the pilot report prints

Every decision comes from ``rules.stops_from_work_orders`` (fixed rules, no LLM); this file only shapes HTTP.
Confirm re-runs the rules on the uploaded file rather than trusting a list sent back by the browser, and returns
the file's SHA-256 so the confirmed list can be tied to the export it came from.

Not stored yet: ``downtime_event.source`` only allows file / opcua / mqtt (migration 0024), so storing these as
stops needs a migration (see the brief 149 PR, "Integration notes"). Read-only toward the CMMS, always.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import PurePath
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from rules import stops_from_work_orders as sw

from ..deps import read_upload, require

log = logging.getLogger("api.derived_stops")
router = APIRouter(tags=["derived-stops"])

MAX_BYTES = 5 * 1024 * 1024        # one line's work orders for a few months; bigger exports: split them
MAX_LINE_ASSETS = 500
MAX_EXCLUDED = 5000
MAX_CONSIDERED_SHOWN = 2000
_EXTS = {".csv", ".txt"}
_FIELDS = ("format", "column_map", "day_first", "line_assets", "cap_minutes", "excluded_refs", "reviewed_by")
STORAGE_NOTE = ("Not stored yet: the confirmed list is returned for the pilot report. Storing it as stops needs a "
                "database change that is planned.")

Method = Literal["downtime_field", "started_completed", "opened_completed_capped", "no_end"]


# ---- schemas ----------------------------------------------------------------------------------------

class DerivedStopsReason(BaseModel):
    rule: str = Field(description="type | priority | words | pm_schedule | asset_not_on_line | no_asset | no_signal")
    text: str
    for_breakdown: bool = Field(description="True: points to a breakdown. False: points away (and excludes)")


class DerivedStopsOrder(BaseModel):
    work_order_id: str
    asset: Optional[str]
    source_row: Optional[int] = Field(description="Provenance: 1-based line in the export (header is 1)")
    is_breakdown: bool
    reasons: list[DerivedStopsReason]


class DerivedStopsStop(BaseModel):
    ref: str = Field(description="Stable id: wo: plus the work order ids it was built from")
    machine: str
    start: datetime
    end: Optional[datetime]
    minutes: Optional[float]
    fault_code: Optional[str]
    duration_method: Method = Field(description="Least trusted method among the stop's work orders")
    capped: bool
    work_orders: list[str]
    methods: list[Method]
    reasons: list[DerivedStopsReason]
    notes: list[str] = Field(description="How each work order was timed, in plain words")


class DerivedStopsRejected(BaseModel):
    row: int
    reason: str


class DerivedStopsFound(BaseModel):
    label: str = Field(description='Always "Stops found in work orders": never a stop log')
    not_a_stop_log: str
    method_version: str
    method_doc: str
    method_labels: dict[str, str]
    format: str
    file_sha256: str
    cap_minutes: int
    line_checked: bool = Field(description="True when the line's assets were given and checked")
    work_orders: int
    breakdown_orders: int
    method_counts: dict[str, int]
    stops: list[DerivedStopsStop]
    considered: list[DerivedStopsOrder] = Field(description="Every work order with its decision and reasons")
    considered_truncated: bool
    rejected: list[DerivedStopsRejected]


class DerivedStopsImpactStop(BaseModel):
    """The stop-log shape ``rules.impact`` takes (brief 140)."""
    ref: str
    machine: str
    start: datetime
    end: Optional[datetime]
    fault_code: Optional[str]


class DerivedStopsConfirmed(BaseModel):
    label: str
    not_a_stop_log: str
    method_version: str
    method_note: str = Field(description="The sentence the pilot report prints next to numbers built on these")
    reviewed_by: str
    reviewed_at: datetime
    file_sha256: str
    included: list[DerivedStopsStop]
    excluded_refs: list[str]
    unknown_refs: list[str] = Field(description="Exclusions that matched no stop (the file changed?)")
    impact_stops: list[DerivedStopsImpactStop]
    stored: bool
    storage_note: str


# ---- helpers ----------------------------------------------------------------------------------------

def _reason(r: sw.Reason) -> DerivedStopsReason:
    return DerivedStopsReason(rule=r.rule, text=r.text, for_breakdown=r.for_breakdown)


def _stop(s: sw.DerivedStop) -> DerivedStopsStop:
    return DerivedStopsStop(
        ref=s.ref, machine=s.machine, start=s.start, end=s.end, minutes=s.minutes, fault_code=s.fault_code,
        duration_method=s.duration_method, capped=s.capped, work_orders=list(s.work_orders),
        methods=list(s.methods), reasons=[_reason(r) for r in s.reasons], notes=list(s.notes))


def _json_list(fields: dict[str, str], name: str, cap: int) -> Optional[list[str]]:
    raw = (fields.get(name) or "").strip()
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(422, f"{name} must be a JSON list of strings") from None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise HTTPException(422, f"{name} must be a JSON list of strings")
    if len(value) > cap:
        raise HTTPException(422, f"{name} has more than {cap} entries")
    return [v.strip() for v in value if v.strip()]


def _options(filename: str, fields: dict[str, str]) -> dict[str, Any]:
    if PurePath(filename or "").suffix.lower() not in _EXTS:
        raise HTTPException(415, "Work orders must be a .csv export")
    fmt = (fields.get("format") or "").strip() or None
    if fmt == "auto":
        fmt = None
    if fmt is not None and fmt not in ("maximo", "sap_pm", "fiix", "generic"):
        raise HTTPException(422, "format must be maximo, sap_pm, fiix, generic or auto")
    column_map = None
    if fields.get("column_map"):
        try:
            column_map = json.loads(fields["column_map"])
        except json.JSONDecodeError:
            raise HTTPException(422, "column_map must be a JSON object of field -> header") from None
        if not isinstance(column_map, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in column_map.items()):
            raise HTTPException(422, "column_map must be a JSON object of field -> header")
        column_map = {k: v for k, v in column_map.items() if v} or None
    day_first = None
    if fields.get("day_first"):
        day_first = fields["day_first"].strip().lower() in ("1", "true", "yes", "on")
    cap = sw.CAP_MINUTES
    if (fields.get("cap_minutes") or "").strip():
        try:
            cap = int(fields["cap_minutes"])
        except ValueError:
            raise HTTPException(422, "cap_minutes must be a whole number of minutes") from None
        if not 15 <= cap <= 1440:
            raise HTTPException(422, "cap_minutes must be between 15 and 1440")
    return {"format": fmt, "column_map": column_map, "day_first": day_first, "cap_minutes": cap,
            "line_assets": _json_list(fields, "line_assets", MAX_LINE_ASSETS)}


def _derive(data: bytes, o: dict[str, Any]) -> tuple[sw.ExportRead, sw.Derivation]:
    read = sw.read_export(data, format=o["format"], column_map=o["column_map"], day_first=o["day_first"])
    return read, sw.derive_stops(read.records, line_assets=o["line_assets"], cap_minutes=o["cap_minutes"])


def _found(data: bytes, o: dict[str, Any]) -> DerivedStopsFound:
    read, d = _derive(data, o)
    return DerivedStopsFound(
        label=sw.LABEL, not_a_stop_log=sw.NOT_A_STOP_LOG, method_version=sw.METHOD_VERSION,
        method_doc=sw.METHOD_DOC, method_labels=sw.METHOD_LABELS, format=read.format,
        file_sha256=hashlib.sha256(data).hexdigest(), cap_minutes=d.cap_minutes, line_checked=d.line_checked,
        work_orders=len(d.considered), breakdown_orders=d.breakdown_orders, method_counts=d.method_counts,
        stops=[_stop(s) for s in d.stops],
        considered=[DerivedStopsOrder(work_order_id=c.work_order_id, asset=c.asset, source_row=c.source_row,
                                      is_breakdown=c.is_breakdown, reasons=[_reason(r) for r in c.reasons])
                    for c in d.considered[:MAX_CONSIDERED_SHOWN]],
        considered_truncated=len(d.considered) > MAX_CONSIDERED_SHOWN,
        rejected=[DerivedStopsRejected(row=r, reason=why) for r, why in read.rejected[:200]])


def _confirmed(data: bytes, o: dict[str, Any], excluded: list[str], who: str) -> DerivedStopsConfirmed:
    _, d = _derive(data, o)
    try:
        r = sw.review(d, excluded, reviewed_by=who)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return DerivedStopsConfirmed(
        label=r.label, not_a_stop_log=sw.NOT_A_STOP_LOG, method_version=r.method_version,
        method_note=r.method_note, reviewed_by=r.reviewed_by, reviewed_at=datetime.now(timezone.utc),
        file_sha256=hashlib.sha256(data).hexdigest(), included=[_stop(s) for s in r.included],
        excluded_refs=[s.ref for s in r.excluded], unknown_refs=r.unknown_refs,
        impact_stops=[DerivedStopsImpactStop(ref=s.ref, machine=s.machine, start=s.start, end=s.end,
                                             fault_code=s.fault_code) for s in r.included],
        stored=False, storage_note=STORAGE_NOTE)


# ---- routes -----------------------------------------------------------------------------------------

@router.post("/derived-stops/find", response_model=DerivedStopsFound)
async def find_derived_stops(request: Request, principal=Depends(require("ingest:write"))) -> DerivedStopsFound:
    filename, data, fields = await read_upload(request, MAX_BYTES, fields=_FIELDS)
    o = _options(filename, fields)
    out = await run_in_threadpool(_found, data, o)
    log.info("derived stops found", extra={"event": "derived_stops.find", "work_orders": out.work_orders,
                                           "stops": len(out.stops)})
    return out


@router.post("/derived-stops/confirm", response_model=DerivedStopsConfirmed)
async def confirm_derived_stops(request: Request,
                                principal=Depends(require("plant:write"))) -> DerivedStopsConfirmed:
    filename, data, fields = await read_upload(request, MAX_BYTES, fields=_FIELDS)
    o = _options(filename, fields)
    excluded = _json_list(fields, "excluded_refs", MAX_EXCLUDED) or []
    who = (fields.get("reviewed_by") or "").strip()
    if not who:
        raise HTTPException(422, "reviewed_by is required: a person confirms the list")
    if len(who) > 120:
        raise HTTPException(422, "reviewed_by is longer than 120 characters")
    out = await run_in_threadpool(_confirmed, data, o, excluded, who)
    log.info("derived stops confirmed", extra={"event": "derived_stops.confirm", "stops": len(out.included),
                                               "excluded": len(out.excluded_refs)})
    return out
