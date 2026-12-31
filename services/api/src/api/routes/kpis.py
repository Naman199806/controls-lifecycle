"""MES / downtime imports and line KPIs (read-only copies of MES exports; nothing goes back to the MES).

POST /kpis/preview              detect kind (downtime log or production counts), first rows, mapping
POST /kpis/import               parse + match machines/lines + store (CSV or XLSX)
GET  /kpis/imports/{id}         result summary of one import (bad rows, unmatched references)
GET  /lines/{id}/kpis           OEE with formula and inputs, trend, per shift, loss Pareto, MTBF/MTTR
GET  /kpis/summary              dashboard: OEE this week across lines and the top loss

Every number comes from `rules.kpi` (deterministic, cited definitions); no LLM.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import PurePath
from typing import Any, Literal, Optional, Union
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from .. import downtime as downtime_api
from ..db import tenant_db
from ..schemas.parts_not_read import PartsNotReadOut
from ..reading_choice import ReadingOut, decimal_field, format_key, keep, readings_out, with_kept
from ..deps import read_upload, require

router = APIRouter(tags=["kpis"])

SYNC_MAX_BYTES = 5 * 1024 * 1024    # MES exports are small; bigger files: split them (see PR notes)
PREVIEW_ROWS = 20
MAX_SHOWN = 200
MAX_DAYS = 92
_EXTS = {".csv", ".txt", ".xlsx"}
_FIELDS = ("kind", "column_map", "day_first", "decimal")

Kind = Literal["downtime", "production"]


# ---- schemas ------------------------------------------------------------------------------

class KpiRejectedRow(BaseModel):
    row: int
    reason: str


class KpiUnmatchedRow(BaseModel):
    row: int
    machine_ref: Optional[str]
    line_ref: Optional[str]
    reason: str
    waiting: bool = Field(default=False, description="Its machine name is a question a person has not answered")


class KpiPreviewOut(BaseModel):
    readings: list[ReadingOut] = Field(default_factory=list, description="Columns that could be read both ways")
    detected_kind: Optional[Kind] = Field(description="Kind detected from the headers; null means pick one")
    kind: Optional[Kind]
    needs_mapping: bool = Field(description="True when a kind or column mapping must be set before importing")
    message: Optional[str] = Field(default=None, description="Why the file cannot be imported as is")
    file_type: Literal["csv", "xlsx"]
    headers: list[str]
    column_map: dict[str, str] = Field(description="field -> header used (or suggested)")
    fields: list[str] = Field(description="Fields a column mapping may set for this kind")
    day_first: Optional[bool]
    rows: list[dict[str, Union[str, int]]] = Field(description="First 20 data rows as read, with row_number")
    total_rows: int
    valid_rows: int
    rejected: list[KpiRejectedRow]


class KpiImportOut(BaseModel):
    readings: list[ReadingOut] = Field(default_factory=list, description="Columns that could be read both ways")
    id: UUID
    filename: str
    kind: Kind
    file_type: Literal["csv", "xlsx"]
    total_rows: int
    imported_rows: int
    rejected_rows: int
    matched_rows: int
    unmatched_rows: int
    waiting_rows: int = Field(default=0, description="Rows waiting for an answer about a machine name")
    rejected: list[KpiRejectedRow]
    unmatched: list[KpiUnmatchedRow]
    warnings: list[dict[str, Any]] = []
    created_at: Optional[datetime] = None


class KpiWindow(BaseModel):
    start: datetime
    end: datetime
    days: float


class KpiInputs(BaseModel):
    period_minutes: float
    planned_downtime_minutes: float
    planned_production_minutes: float
    unplanned_downtime_minutes: float
    run_minutes: float
    total_count: int
    good_count: int
    scrap_count: int
    ideal_output_minutes: float
    periods: int


class KpiOee(BaseModel):
    key: str
    label: str
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]
    oee: Optional[float]
    inputs: KpiInputs
    formula: dict[str, str] = Field(description="Each KPI's formula with this period's numbers filled in")
    warnings: list[str]
    source: str = Field(description="Where the definitions come from (rule source)")
    parts_not_read: Optional[PartsNotReadOut] = Field(
        default=None, description="Parts made while not read; availability, performance, quality and OEE leave them out")


class KpiChange(BaseModel):
    oee_points: Optional[float]
    availability_points: Optional[float]
    performance_points: Optional[float]
    quality_points: Optional[float]
    direction: Literal["up", "down", "flat", "unknown"]


class KpiLoss(BaseModel):
    key: str
    label: str
    machine_id: Optional[str]
    machine_name: Optional[str]
    machine_href: Optional[str] = Field(description="Machine page; its lifecycle and spares risk live there")
    risk_score: Optional[int] = Field(default=None, description="The machine's last saved risk score, if any")
    reason_code: Optional[str]
    reason_text: Optional[str]
    minutes: float
    events: int
    share: float
    cumulative_share: float


class KpiReliability(BaseModel):
    machine_id: str
    machine_name: Optional[str]
    failures: int
    downtime_minutes: float
    planned_minutes: float
    basis_minutes: float
    mtbf_minutes: Optional[float]
    mttr_minutes: Optional[float]
    formula: dict[str, str]


class KpiRef(BaseModel):
    id: UUID
    name: str


class KpiDataCounts(BaseModel):
    runs: int
    events: int


class KpiGap(BaseModel):
    """A stretch nothing could be read for (brief 336): not counted as running or stopped."""
    start: datetime
    end: datetime
    reason: str


class LineKpisOut(BaseModel):
    line: KpiRef
    window: KpiWindow
    previous_window: KpiWindow
    current: KpiOee
    previous: KpiOee
    change: KpiChange
    trend: list[KpiOee] = Field(description="OEE per day in the window")
    by_shift: list[KpiOee]
    by_machine: list[KpiOee] = Field(description="Only when counts are reported per machine")
    pareto_reason: list[KpiLoss]
    pareto_machine: list[KpiLoss]
    top_losses: list[KpiLoss]
    reliability: list[KpiReliability]
    planned_downtime_minutes: float
    data: KpiDataCounts
    source: str
    gaps: list[KpiGap] = Field(default_factory=list, description="Stretches nothing could be read for, oldest first")
    gap_machines: list[str] = Field(default_factory=list, description="The machines the unread source feeds")
    downtime: Optional[downtime_api.DowntimeOut] = Field(
        default=None, description="The window's downtime and the source the losses and MTTR are counted from")


class KpiLineSummary(BaseModel):
    id: UUID
    name: str
    href: str
    oee: Optional[float]
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]


class KpiTopLoss(KpiLoss):
    line_id: Optional[str]
    line_name: Optional[str]


class KpiSummaryOut(BaseModel):
    has_data: bool
    window: KpiWindow
    current: KpiOee
    previous: KpiOee
    change: KpiChange
    top_loss: Optional[KpiTopLoss]
    lines: list[KpiLineSummary]
    source: str
    downtime_sources: dict[str, int] = Field(default_factory=dict, description="Lines counted from each source")


# ---- helpers ------------------------------------------------------------------------------

def _options(filename: str, fields: dict[str, str]) -> dict[str, Any]:
    if PurePath(filename or "").suffix.lower() not in _EXTS:
        raise HTTPException(415, "MES exports must be .csv or .xlsx")
    from parser.mes import KINDS

    kind = (fields.get("kind") or "").strip() or None
    if kind == "auto":
        kind = None
    if kind is not None and kind not in KINDS:
        raise HTTPException(422, f"kind must be one of {list(KINDS)} or auto")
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
    return {"kind": kind, "column_map": column_map or None, "day_first": day_first, "decimal": decimal_field(fields)}


def _import_out(i: Any) -> KpiImportOut:
    return KpiImportOut(
        id=i.id, filename=i.filename, kind=i.kind, file_type=i.file_type, total_rows=i.total_rows,
        imported_rows=i.imported_rows, rejected_rows=i.rejected_rows, matched_rows=i.matched_rows,
        unmatched_rows=max(i.imported_rows - i.matched_rows, 0), waiting_rows=getattr(i, "waiting_rows", 0),
        rejected=[KpiRejectedRow(**r) for r in i.rejected[:MAX_SHOWN]],
        unmatched=[KpiUnmatchedRow(**u) for u in i.unmatched[:MAX_SHOWN]],
        warnings=list(getattr(i, "warnings", None) or [])[:MAX_SHOWN], created_at=i.created_at)


def _window(end: Optional[str], days: int) -> tuple[datetime, datetime]:
    if end:
        try:
            e = datetime.fromisoformat(end.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(422, "end must be an ISO 8601 date or date-time") from None
        e = e.replace(tzinfo=timezone.utc) if e.tzinfo is None else e.astimezone(timezone.utc)
    else:
        e = datetime.now(timezone.utc)
    return e - timedelta(days=days), e


def _periods(runs: list[Any]):
    from rules.kpi import Period

    return [Period(line_id=str(r.line_id) if r.line_id else None,
                   machine_id=str(r.machine_id) if r.machine_id else None, shift=r.shift,
                   start=r.started_at, end=r.ended_at, good=r.good, scrap=r.scrap,
                   ideal_cycle_seconds=r.ideal_cycle_seconds, ref=f"{r.source_file} row {r.source_row}")
            for r in runs]


def _stops(events: list[Any]):
    from rules.kpi import Stop

    return [Stop(line_id=str(e.line_id) if e.line_id else None,
                 machine_id=str(e.machine_id) if e.machine_id else None, start=e.started_at,
                 end=e.ended_at, planned=e.planned, oee_loss=getattr(e, "oee_loss", None), reason_code=e.reason_code,
                 reason_text=e.reason_text, ref=f"{e.source_file} row {e.source_row}")
            for e in events]


def _oee_out(o: Any, label: Optional[str] = None, unread: Optional[dict] = None) -> KpiOee:
    d = o.model_dump()
    return KpiOee(**d, label=label or o.key, parts_not_read=unread)


def _not_read(rows: list[Any], rep: Any, windows: list[Any]) -> dict[str, Any]:
    """The parts not read of each thing the report shows (rules.signals.parts_not_read), keyed as its rows are."""
    from rules.signals import parts_not_read

    start, stop = rep.window.start, rep.window.end

    def cut(a: datetime, b: datetime) -> tuple[datetime, datetime]:
        return max(a, start), min(b, stop)

    def day(key: str) -> list[tuple[datetime, datetime]]:
        a = datetime.fromisoformat(key).replace(tzinfo=timezone.utc)
        return [cut(a, a + timedelta(days=1))]

    return {
        "current": parts_not_read(rows, [(start, stop)]),
        "previous": parts_not_read(rows, [(rep.previous_window.start, rep.previous_window.end)]),
        "day": {o.key: parts_not_read(rows, day(o.key)) for o in rep.trend},
        "shift": {o.key: parts_not_read(rows, [cut(w.start, w.end) for w in windows if w.name == o.key])
                  for o in rep.by_shift},
        "machine": {o.key: parts_not_read([r for r in rows if r.machine_id == o.key], [(start, stop)])
                    for o in rep.by_machine},
    }


def _loss(p: Any, names: dict[str, str], risk: dict[str, Optional[int]]) -> KpiLoss:
    mid = p.machine_id
    return KpiLoss(key=p.key, label=(p.label if not mid else p.label.replace(mid, names.get(mid, mid), 1)),
                   machine_id=mid, machine_name=names.get(mid) if mid else None,
                   machine_href=f"/machines/{mid}" if mid else None, risk_score=risk.get(mid) if mid else None,
                   reason_code=p.reason_code, reason_text=p.reason_text, minutes=p.minutes, events=p.events,
                   share=p.share, cumulative_share=p.cumulative_share)


def _machine_names(s: Any, events: list[Any]) -> dict[str, str]:
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet (see PR notes)

    names = {str(e.machine_id): e.machine_name for e in events if e.machine_id and e.machine_name}
    missing = sorted({e.machine_id for e in events if e.machine_id and str(e.machine_id) not in names}, key=str)
    if missing:
        names.update({str(k): v for k, v in kpi_store.machine_names(s, missing).items()})
    return names


def _risk(s: Any, machine_ids: list[str]) -> dict[str, Optional[int]]:
    """Last saved risk score of each top-loss machine (links losses to lifecycle / spares risk)."""
    import store

    saved = store.risk_scores.latest_scores(s, [UUID(m) for m in machine_ids])
    return {m: saved.get(UUID(m)) for m in machine_ids}


def _w(w: Any) -> KpiWindow:
    return KpiWindow(start=w.start, end=w.end, days=w.days)


# ---- routes: import -----------------------------------------------------------------------

@router.post("/kpis/preview", response_model=KpiPreviewOut)
async def preview_mes_export(request: Request, principal=Depends(require("ingest:write"))) -> KpiPreviewOut:
    filename, data, fields = await read_upload(request, SYNC_MAX_BYTES, fields=_FIELDS)
    opts = _options(filename, fields)
    return await run_in_threadpool(_preview_kept, principal, data, opts)


def _key(data: bytes) -> str:
    from parser.mes import preview_mes

    return format_key("mes", preview_mes(data, 0)[0])


def _preview_kept(principal, data: bytes, opts: dict[str, Any]) -> KpiPreviewOut:
    return _preview(data, with_kept(principal, _key(data), opts))


def _preview(data: bytes, opts: dict[str, Any]) -> KpiPreviewOut:
    from parser.mes import FIELDS, MesParseError, detect_kind, import_mes, preview_mes

    headers, rows = preview_mes(data, PREVIEW_ROWS)
    file_type = "xlsx" if data[:4] == b"PK" else "csv"
    detected = detect_kind(headers)
    kind = opts["kind"] or detected
    base = dict(detected_kind=detected, file_type=file_type, headers=headers, rows=rows,
                fields=list(FIELDS[kind]) if kind else [])
    try:
        r = import_mes(data, **opts)
    except MesParseError as e:
        if e.code != "PARSER_MES_INVALID" or "headers" not in e.details:
            raise
        # Not importable yet: the mapping editor fills in what is missing.
        return KpiPreviewOut(**base, kind=kind, needs_mapping=True, message=e.message,
                             column_map=opts["column_map"] or {}, day_first=opts["day_first"], total_rows=0,
                             valid_rows=0, rejected=[])
    return KpiPreviewOut(**base, kind=r.kind, needs_mapping=False, column_map=r.column_map, day_first=r.day_first,
                         total_rows=r.total_rows, valid_rows=r.valid_rows, readings=readings_out(r.readings),
                         rejected=[KpiRejectedRow(row=x.row_number, reason=x.reason) for x in r.rejected[:MAX_SHOWN]])


@router.post("/kpis/import", response_model=KpiImportOut)
async def import_mes_export(request: Request, principal=Depends(require("ingest:write"))) -> KpiImportOut:
    filename, data, fields = await read_upload(request, SYNC_MAX_BYTES, fields=_FIELDS)
    opts = _options(filename, fields)
    return await run_in_threadpool(_import_sync, principal, data, filename, opts)


def _import_sync(principal, data: bytes, filename: str, opts: dict[str, Any]) -> KpiImportOut:
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet (see PR notes)
    from parser.mes import import_mes

    key = _key(data)
    result = import_mes(data, **with_kept(principal, key, opts))  # parse errors -> 422 before anything is written
    with tenant_db(principal) as s:
        keep(s, key, opts)
        out = _import_out(kpi_store.save_import(s, PurePath(filename).name, result))
    return out.model_copy(update={"readings": readings_out(result.readings)})


@router.get("/kpis/imports/{import_id}", response_model=KpiImportOut)
def get_mes_import(import_id: UUID, principal=Depends(require("plant:read"))) -> KpiImportOut:
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet (see PR notes)

    with tenant_db(principal) as s:
        return _import_out(kpi_store.get_import(s, import_id))


# ---- routes: KPIs -------------------------------------------------------------------------

@router.get("/lines/{line_id}/kpis", response_model=LineKpisOut)
def line_kpis(line_id: UUID, days: int = Query(default=7, ge=1, le=MAX_DAYS),
              end: Optional[str] = Query(default=None, description="Window end (ISO 8601, UTC); default now"),
              principal=Depends(require("plant:read"))) -> LineKpisOut:
    import store
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet (see PR notes)
    from rules.kpi import line_report
    from store.not_read import line_not_read

    from .connections import _shift_windows

    start, stop = _window(end, days)
    prev_start = start - (stop - start)
    with tenant_db(principal) as s:
        line = kpi_store.line_names(s, [line_id]).get(line_id)
        runs = kpi_store.period_rows(s, line_id, prev_start, stop)     # 404 for another tenant's line
        events = kpi_store.events_for_line(s, line_id, prev_start, stop)
        if line is None:
            line = store.lines.get(s, line_id).name
        names = _machine_names(s, events)
        unread = line_not_read(s, line_id, start, stop, source=kpi_store) or {"gaps": [], "machines": []}
        down = downtime_api.of_line(s, line_id, start, stop)
        if down.source == "work_orders":
            names.update({x.machine_id: x.machine_name for x in down.records if x.machine_name})
        rep = line_report(_periods(runs), _stops(events), start=start, end=stop, line_id=str(line_id),
                          downtime_stops=downtime_api.kpi_stops(down))
        risk = _risk(s, sorted({p.machine_id for p in rep.top_losses if p.machine_id}))
        missed = kpi_store.unread_rows(s, line_id, prev_start, stop)
        nr = _not_read(missed, rep, (_shift_windows(s, line_id, start, stop) or []) if missed else [])
    in_window = sum(1 for r in runs if start <= r.started_at < stop)
    ev_window = sum(1 for e in events if e.ended_at > start and e.started_at < stop)
    return LineKpisOut(
        line=KpiRef(id=line_id, name=line), window=_w(rep.window), previous_window=_w(rep.previous_window),
        current=_oee_out(rep.current, "This period", nr["current"]),
        previous=_oee_out(rep.previous, "Previous period", nr["previous"]),
        change=KpiChange(**rep.change.model_dump()),
        trend=[_oee_out(o, unread=nr["day"][o.key]) for o in rep.trend],
        by_shift=[_oee_out(o, f"Shift {o.key}", nr["shift"][o.key]) for o in rep.by_shift],
        by_machine=[_oee_out(o, names.get(o.key, o.key), nr["machine"][o.key]) for o in rep.by_machine],
        pareto_reason=[_loss(p, names, {}) for p in rep.pareto_reason],
        pareto_machine=[_loss(p, names, risk) for p in rep.pareto_machine],
        top_losses=[_loss(p, names, risk) for p in rep.top_losses],
        reliability=[KpiReliability(**r.model_dump(), machine_name=names.get(r.machine_id)) for r in rep.reliability],
        planned_downtime_minutes=rep.planned_downtime_minutes,
        data=KpiDataCounts(runs=in_window, events=ev_window), source=rep.source,
        gaps=[KpiGap(**g) for g in unread["gaps"]], gap_machines=unread["machines"],
        downtime=downtime_api.out(down))


@router.get("/lines/{line_id}/downtime", response_model=downtime_api.DowntimeDetailOut)
def line_downtime(line_id: UUID, start: datetime = Query(description="Window start (ISO 8601, UTC)"),
                  end: datetime = Query(description="Window end (ISO 8601, UTC)"),
                  principal=Depends(require("plant:read"))) -> downtime_api.DowntimeDetailOut:
    """One line's downtime in a window, and the stops that are in only one of its two records (brief 357)."""
    start, end = (x.replace(tzinfo=timezone.utc) if x.tzinfo is None else x for x in (start, end))
    if not timedelta(0) < end - start <= timedelta(days=MAX_DAYS + 1):
        raise HTTPException(422, f"end must be after start, at most {MAX_DAYS} days")
    with tenant_db(principal) as s:
        return downtime_api.detail(downtime_api.of_line(s, line_id, start, end))


@router.get("/machines/{machine_id}/downtime", response_model=downtime_api.MachineDowntimeOut)
def machine_downtime(machine_id: UUID, days: int = Query(default=30, ge=1, le=MAX_DAYS),
                     end: Optional[str] = Query(default=None, description="Window end (ISO 8601, UTC); default now"),
                     principal=Depends(require("plant:read"))) -> downtime_api.MachineDowntimeOut:
    """One machine's downtime by day and reason, from the same record as its line's number (brief 364)."""
    import store
    from store import downtime as downtime_read

    start, stop = _window(end, days)
    with tenant_db(principal) as s:
        line_id = store.machines.get(s, machine_id).line_id          # 404 for another tenant's machine
        records = downtime_read.line_records(s, line_id, start, stop)
    return downtime_api.machine_out(records, machine_id, line_id, start, stop)


@router.get("/kpis/summary", response_model=KpiSummaryOut)
def kpi_summary(days: int = Query(default=7, ge=1, le=MAX_DAYS),
                end: Optional[str] = Query(default=None, description="Window end (ISO 8601, UTC); default now"),
                principal=Depends(require("plant:read"))) -> KpiSummaryOut:
    """Dashboard tiles: OEE this week across every line with counts, and the single biggest loss."""
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet (see PR notes)
    from rules.kpi import KPI_SOURCE, Window, compare, oee, oee_by, pareto

    start, stop = _window(end, days)
    prev_start = start - (stop - start)
    with tenant_db(principal) as s:
        runs = kpi_store.runs_between(s, prev_start, stop)
        events = kpi_store.events_between(s, prev_start, stop)
        periods, stops = _periods(runs), _stops(events)
        cur = [p for p in periods if start <= p.start < stop]
        prev = [p for p in periods if prev_start <= p.start < start]
        cur_stops = [x for x in stops if x.end > start and x.start < stop]
        current, previous = oee(cur, stops, key="current"), oee(prev, stops, key="previous")
        per_line = oee_by(cur, stops, "line")
        line_ids = sorted({p.id for p in kpi_store.all_lines(s)}, key=str)
        down = downtime_api.of_lines(s, line_ids, start, stop)
        lost = [x for d in down.values() for x in downtime_api.kpi_stops(d)]
        losses = pareto(lost, "machine_reason", start=start, end=stop)[:1]
        line_names = kpi_store.line_names(s, line_ids)
        names = _machine_names(s, [e for e in events if e.ended_at > start and e.started_at < stop])
        names.update({x.machine_id: x.machine_name for d in down.values() for x in d.records if x.machine_name})
        risk = _risk(s, [losses[0].machine_id] if losses and losses[0].machine_id else [])
    top = None
    if losses:
        loss = _loss(losses[0], names, risk)
        line_of = next((x.line_id for x in lost if x.machine_id == loss.machine_id), None)
        top = KpiTopLoss(**loss.model_dump(), line_id=line_of,
                         line_name=line_names.get(UUID(line_of)) if line_of else None)
    window = Window(start=start, end=stop)
    return KpiSummaryOut(
        has_data=bool(cur or cur_stops or lost),
        downtime_sources={name: sum(1 for d in down.values() if d.source == name)
                          for name in ("stop_log", "work_orders")}, window=_w(window), current=_oee_out(current, "This period"),
        previous=_oee_out(previous, "Previous period"), change=KpiChange(**compare(current, previous).model_dump()),
        top_loss=top,
        lines=[KpiLineSummary(id=UUID(o.key), name=line_names.get(UUID(o.key), o.key), href=f"/lines/{o.key}/kpis",
                              oee=o.oee, availability=o.availability, performance=o.performance, quality=o.quality)
               for o in per_line],
        source=KPI_SOURCE)


__all__ = ["router"]
