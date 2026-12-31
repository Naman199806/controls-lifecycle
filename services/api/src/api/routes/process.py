"""Process parameters and drift (brief 77): historian / MES / PLC-log CSV exports, spec limits, SPC.

POST /machines/{id}/process/import        upload a process-data CSV (wide or long); every parameter re-evaluated
POST /machines/{id}/process/specs         upload a spec-limit CSV (parameter, unit, target, LSL, USL)
GET  /machines/{id}/process/parameters    parameters with their last status, Cpk and limits
GET  /machines/{id}/process/events        SPC flags and out-of-spec runs, newest first, each citing its rule
GET  /process/parameters/{id}             one parameter
GET  /process/parameters/{id}/chart       control chart: downsampled points, limits, spec, flags, events
PUT  /process/parameters/{id}/spec        spec limits typed in by a person
PUT  /process/parameters/{id}/baseline    the reference period control limits come from
POST /process/parameters/{id}/explain     optional AI note on likely causes (labelled), when assistant tools exist

Flags are decided by rules.spc (deterministic, cited). AI only explains, and only when the assistant has
tools for the machine's manuals and work orders; otherwise the note is omitted. Read-only toward plant
systems: nothing here writes to a PLC, MES or historian.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import PurePath
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from ..core.ai_switch import why_no_ai
from ..db import tenant_db
from ..reading_choice import ReadingOut, csv_headers, decimal_field, format_key, keep, readings_out, with_kept
from ..deps import read_upload, require

router = APIRouter(tags=["process"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_ROWS = 200_000
MAX_CHART_POINTS = 2_000
DEFAULT_CHART_POINTS = 600
MAX_REJECTED_SHOWN = 200
_EXTS = {".csv", ".txt"}
_FIELDS = ("layout", "timestamp_column", "tag_column", "value_column", "unit_column", "day_first", "decimal")
AI_LABEL = "AI suggestion · needs review"
RULE_LABEL = "Rule verdict"

Status = Literal["in_control", "drifting", "out_of_spec", "insufficient_data"]


# ---- schemas ----------------------------------------------------------------------------------

class ParameterOut(BaseModel):
    id: UUID
    machine_id: UUID
    name: str
    unit: Optional[str]
    target: Optional[float]
    lsl: Optional[float]
    usl: Optional[float]
    spec_source: Optional[Literal["csv", "manual"]]
    spec_note: Optional[str]
    baseline_start: Optional[datetime]
    baseline_end: Optional[datetime]
    status: Status
    flag_count: int
    event_count: int
    cpk: Optional[float]
    center: Optional[float]
    ucl: Optional[float]
    lcl: Optional[float]
    sample_count: int
    first_ts: Optional[datetime]
    last_ts: Optional[datetime]
    last_value: Optional[float]
    evaluated_at: Optional[datetime]


class ParameterPage(BaseModel):
    items: list[ParameterOut]
    next_cursor: Optional[str] = None


class RejectedCellOut(BaseModel):
    row: int
    column: str
    reason: str


class RejectedRowOut(BaseModel):
    row: int
    reason: str


class ImportOut(BaseModel):
    readings: list[ReadingOut] = Field(default_factory=list, description="Columns that could be read both ways")
    id: UUID
    filename: str
    layout: Literal["wide", "long"]
    total_rows: int
    imported_samples: int
    rejected_rows: int
    rejected: list[RejectedCellOut]
    parameters: list[ParameterOut]


class SpecImportOut(BaseModel):
    applied: list[ParameterOut]
    rejected: list[RejectedRowOut]


class SpecIn(BaseModel):
    lsl: Optional[float] = None
    usl: Optional[float] = None
    target: Optional[float] = None
    unit: Optional[str] = Field(default=None, max_length=40)
    note: Optional[str] = Field(default=None, max_length=300)


class BaselineIn(BaseModel):
    start: Optional[datetime] = None
    end: Optional[datetime] = None


class EventOut(BaseModel):
    id: UUID
    parameter_id: UUID
    parameter_name: str
    unit: Optional[str]
    kind: Literal["spc_rule", "out_of_spec"]
    rule_id: str
    title: str
    direction: Optional[str]
    start_ts: datetime
    end_ts: datetime
    sample_count: int
    peak: Optional[float]
    limit_value: Optional[float]
    citation: str = Field(description="The published rule or the spec limit this event comes from")


class EventPage(BaseModel):
    items: list[EventOut]
    next_cursor: Optional[str] = None


class PointOut(BaseModel):
    ts: datetime
    value: float
    flagged: bool


class LimitsOut(BaseModel):
    center: float
    sigma: float
    ucl: float
    lcl: float
    method: str
    source: str


class BaselineOut(BaseModel):
    start_ts: Optional[datetime]
    end_ts: Optional[datetime]
    n: int


class SpecOut(BaseModel):
    lsl: Optional[float]
    usl: Optional[float]
    target: Optional[float]


class CapabilityOut(BaseModel):
    cp: Optional[float]
    cpk: Optional[float]
    pp: Optional[float]
    ppk: Optional[float]
    source: str


class FlagOut(BaseModel):
    rule_id: str
    title: str
    description: str
    direction: str
    start_index: int
    end_index: int
    start_ts: datetime
    end_ts: datetime
    sample_count: int
    source: str


class SpecEventOut(BaseModel):
    kind: Literal["above_usl", "below_lsl"]
    limit: float
    start_ts: datetime
    end_ts: datetime
    sample_count: int
    peak: float
    source: str


class ChartOut(BaseModel):
    parameter: ParameterOut
    status: Status
    note: str
    trust_label: str = Field(description="Flags are deterministic rule results, never AI")
    total_samples: int
    downsampled: bool
    points: list[PointOut]
    limits: Optional[LimitsOut]
    baseline: Optional[BaselineOut]
    spec: Optional[SpecOut]
    capability: Optional[CapabilityOut]
    flags: list[FlagOut]
    flags_truncated: int
    spec_events: list[SpecEventOut]


class ExplainOut(BaseModel):
    available: bool
    label: str
    text: Optional[str] = None
    citations: list[str] = Field(default_factory=list)
    reason: Optional[str] = Field(default=None, description="Why no note was produced")


# ---- mapping ----------------------------------------------------------------------------------

def _param_out(p: Any) -> ParameterOut:
    return ParameterOut(**{k: getattr(p, k) for k in ParameterOut.model_fields})


def _event_out(e: Any) -> EventOut:
    return EventOut(**{k: getattr(e, k) for k in EventOut.model_fields})


def _spec_of(p: Any):
    from rules.spc import Spec

    if p.lsl is None and p.usl is None:
        return None
    return Spec(lsl=p.lsl, usl=p.usl, target=p.target)


def _spec_source(p: Any, kind: str, limit: float) -> str:
    which = "USL" if kind == "above_usl" else "LSL"
    unit = f" {p.unit}" if p.unit else ""
    origin = {"csv": "spec file", "manual": "entered by a person"}.get(p.spec_source or "", "spec")
    note = f", {p.spec_note}" if p.spec_note else ""
    return f"Spec limit {which} {limit:g}{unit} ({origin}{note})"


# ---- evaluation (rules.spc decides; the store keeps the result) --------------------------------

def _analyze(s, p) -> tuple[Any, list[tuple[datetime, float]]]:
    from rules.spc import analyze
    from store import process_params

    points = process_params.load_samples(s, p.id)
    base = None
    if p.baseline_start is not None and p.baseline_end is not None:
        base = [v for _, v in process_params.load_samples(s, p.id, start=p.baseline_start, end=p.baseline_end)]
    return analyze(points, spec=_spec_of(p), baseline_values=base), points


def _evaluate(s, parameter_id: UUID):
    """Re-run SPC for one parameter and store status, limits and events. Returns (parameter, result, points)."""
    from store import process_params

    p = process_params.get_parameter(s, parameter_id)
    res, points = _analyze(s, p)
    events = [process_params.EventIn(
        kind="spc_rule", rule_id=f.rule_id, title=f.title, direction=f.direction, start_ts=f.start_ts,
        end_ts=f.end_ts, sample_count=f.end_index - f.start_index + 1, citation=f.citation.source)
        for f in res.flags]
    events += [process_params.EventIn(
        kind="out_of_spec", rule_id=e.kind, title="Above USL" if e.kind == "above_usl" else "Below LSL",
        start_ts=e.start_ts, end_ts=e.end_ts, sample_count=e.end_index - e.start_index + 1, peak=e.peak,
        limit_value=e.limit, citation=_spec_source(p, e.kind, e.limit)) for e in res.spec_events]
    lim = res.limits
    saved = process_params.save_evaluation(s, p.id, process_params.EvaluationIn(
        status=res.status, flag_count=len(res.flags) + res.flags_truncated,
        cpk=res.capability.cpk if res.capability else None,
        center=lim.center if lim else None, ucl=lim.ucl if lim else None, lcl=lim.lcl if lim else None,
        events=events))
    return saved, res, points


# ---- upload helpers ---------------------------------------------------------------------------

def _check_ext(filename: str) -> None:
    if PurePath(filename or "").suffix.lower() not in _EXTS:
        raise HTTPException(415, "Process data must be a .csv export")


def _import_options(fields: dict[str, str]) -> dict[str, Any]:
    opts: dict[str, Any] = {}
    layout = (fields.get("layout") or "").strip()
    if layout and layout != "auto":
        opts["layout"] = layout
    for k in ("timestamp_column", "tag_column", "value_column", "unit_column"):
        if (fields.get(k) or "").strip():
            opts[k] = fields[k].strip()
    said = (fields.get("day_first") or "").strip().lower()
    opts["day_first"] = said in ("1", "true", "yes", "on") if said else None
    opts["decimal"] = decimal_field(fields)
    return opts


# ---- routes -----------------------------------------------------------------------------------

@router.post("/machines/{machine_id}/process/import", response_model=ImportOut)
async def import_process_data(machine_id: UUID, request: Request,
                              principal=Depends(require("ingest:write"))) -> ImportOut:
    filename, data, fields = await read_upload(request, MAX_UPLOAD_BYTES, fields=_FIELDS)
    _check_ext(filename)
    return await run_in_threadpool(_import_sync, principal, machine_id, data, filename, _import_options(fields))


def _import_sync(principal, machine_id: UUID, data: bytes, filename: str, opts: dict[str, Any]) -> ImportOut:
    from parser.process import import_process_csv
    from store import process_params

    key = format_key("process", csv_headers(data))
    result = import_process_csv(data, max_rows=MAX_ROWS, **with_kept(principal, key, opts))   # 422 on a bad file
    with tenant_db(principal) as s:
        keep(s, key, opts)
        rec = process_params.save_import(s, machine_id, PurePath(filename).name, result)
        params = [_evaluate(s, pid)[0] for pid in rec.parameter_ids]
    return ImportOut(
        id=rec.id, filename=rec.filename, layout=rec.layout, total_rows=rec.total_rows,
        imported_samples=rec.imported_samples, rejected_rows=rec.rejected_rows,
        rejected=[RejectedCellOut(**r) for r in rec.rejected[:MAX_REJECTED_SHOWN]],
        parameters=[_param_out(p) for p in params], readings=readings_out(result.readings))


@router.post("/machines/{machine_id}/process/specs", response_model=SpecImportOut)
async def import_spec_limits(machine_id: UUID, request: Request,
                             principal=Depends(require("plant:write"))) -> SpecImportOut:
    filename, data, _ = await read_upload(request, 1024 * 1024)
    _check_ext(filename)
    return await run_in_threadpool(_specs_sync, principal, machine_id, data)


def _specs_sync(principal, machine_id: UUID, data: bytes) -> SpecImportOut:
    from parser.process import import_spec_csv
    from store import process_params

    result = import_spec_csv(data)
    with tenant_db(principal) as s:
        applied = process_params.apply_specs(s, machine_id, result.specs)
        params = [_evaluate(s, p.id)[0] for p in applied]
    return SpecImportOut(applied=[_param_out(p) for p in params],
                         rejected=[RejectedRowOut(row=r.row_number, reason=r.reason)
                                   for r in result.rejected[:MAX_REJECTED_SHOWN]])


@router.get("/machines/{machine_id}/process/parameters", response_model=ParameterPage)
def list_process_parameters(machine_id: UUID, cursor: Optional[str] = None,
                            limit: int = Query(default=100, ge=1, le=500),
                            principal=Depends(require("plant:read"))) -> ParameterPage:
    from store import process_params

    with tenant_db(principal) as s:
        page = process_params.list_parameters(s, machine_id, cursor, limit)
    return ParameterPage(items=[_param_out(p) for p in page.items], next_cursor=page.next_cursor)


@router.get("/machines/{machine_id}/process/events", response_model=EventPage)
def list_process_events(machine_id: UUID, parameter_id: Optional[UUID] = None, cursor: Optional[str] = None,
                        limit: int = Query(default=50, ge=1, le=500),
                        principal=Depends(require("plant:read"))) -> EventPage:
    from store import process_params

    with tenant_db(principal) as s:
        page = process_params.list_events(s, machine_id, parameter_id=parameter_id, cursor=cursor, limit=limit)
    return EventPage(items=[_event_out(e) for e in page.items], next_cursor=page.next_cursor)


@router.get("/process/parameters/{parameter_id}", response_model=ParameterOut)
def get_process_parameter(parameter_id: UUID, principal=Depends(require("plant:read"))) -> ParameterOut:
    from store import process_params

    with tenant_db(principal) as s:
        return _param_out(process_params.get_parameter(s, parameter_id))


@router.get("/process/parameters/{parameter_id}/chart", response_model=ChartOut)
def get_process_chart(parameter_id: UUID,
                      max_points: int = Query(default=DEFAULT_CHART_POINTS, ge=20, le=MAX_CHART_POINTS),
                      principal=Depends(require("plant:read"))) -> ChartOut:
    from parser.process import downsample
    from rules.spc import RULES
    from store import process_params

    with tenant_db(principal) as s:
        p = process_params.get_parameter(s, parameter_id)
        res, points = _analyze(s, p)
    flagged: set[int] = set()
    for f in res.flags:
        flagged.update(range(f.start_index, f.end_index + 1))
    for e in res.spec_events:
        flagged.update(range(e.start_index, e.end_index + 1))
    values = [v for _, v in points]
    keep = [i for i in sorted(flagged)][:max_points]           # never more required points than the budget
    idx = downsample(values, max_points, keep=keep)
    lim, bl = res.limits, res.baseline
    return ChartOut(
        parameter=_param_out(p), status=res.status, note=res.note, trust_label=RULE_LABEL,
        total_samples=len(points), downsampled=len(idx) < len(points),
        points=[PointOut(ts=points[i][0], value=points[i][1], flagged=i in flagged) for i in idx],
        limits=LimitsOut(center=lim.center, sigma=lim.sigma, ucl=lim.ucl, lcl=lim.lcl, method=lim.method,
                         source=lim.source) if lim else None,
        baseline=BaselineOut(
            start_ts=p.baseline_start if bl.start is None else (points[bl.start][0] if bl.n else None),
            end_ts=p.baseline_end if bl.start is None else (points[bl.end - 1][0] if bl.n else None),
            n=bl.n) if bl else None,
        spec=SpecOut(lsl=p.lsl, usl=p.usl, target=p.target) if res.spec else None,
        capability=CapabilityOut(cp=res.capability.cp, cpk=res.capability.cpk, pp=res.capability.pp,
                                 ppk=res.capability.ppk, source=res.capability.source) if res.capability else None,
        flags=[FlagOut(rule_id=f.rule_id, title=f.title, description=RULES[f.rule_id].description,
                       direction=f.direction, start_index=f.start_index, end_index=f.end_index,
                       start_ts=f.start_ts, end_ts=f.end_ts, sample_count=f.end_index - f.start_index + 1,
                       source=f.citation.source) for f in res.flags],
        flags_truncated=res.flags_truncated,
        spec_events=[SpecEventOut(kind=e.kind, limit=e.limit, start_ts=e.start_ts, end_ts=e.end_ts,
                                  sample_count=e.end_index - e.start_index + 1, peak=e.peak,
                                  source=_spec_source(p, e.kind, e.limit)) for e in res.spec_events],
    )


@router.put("/process/parameters/{parameter_id}/spec", response_model=ParameterOut)
def set_process_spec(parameter_id: UUID, body: SpecIn, principal=Depends(require("plant:write"))) -> ParameterOut:
    from store import process_params

    with tenant_db(principal) as s:
        process_params.set_spec(s, parameter_id, lsl=body.lsl, usl=body.usl, target=body.target,
                                unit=(body.unit or "").strip() or None, source="manual",
                                note=(body.note or "").strip() or None)
        return _param_out(_evaluate(s, parameter_id)[0])


@router.put("/process/parameters/{parameter_id}/baseline", response_model=ParameterOut)
def set_process_baseline(parameter_id: UUID, body: BaselineIn,
                         principal=Depends(require("plant:write"))) -> ParameterOut:
    from store import process_params

    with tenant_db(principal) as s:
        process_params.set_baseline(s, parameter_id, body.start, body.end)
        return _param_out(_evaluate(s, parameter_id)[0])


# ---- optional AI explanation -----------------------------------------------------------------

def assistant_tools() -> set[str]:
    """Names of the tools the assistant has today (the copilot's tool specs)."""
    from ai.features.copilot import TOOL_SPECS

    return {t.name for t in TOOL_SPECS}


def _has_source_tools(names: set[str]) -> bool:
    return any("manual" in n for n in names) and any("work_order" in n for n in names)


def llm_or_none():
    """The configured LLM, or None: a missing provider omits the note instead of failing."""
    from ..deps import get_llm_dep

    try:
        return get_llm_dep()
    except HTTPException:
        return None


def _question(p: Any, res: Any) -> str:
    unit = f" {p.unit}" if p.unit else ""
    lines = [f"Process parameter '{p.name}'{unit} on this machine has deterministic SPC flags:"]
    for f in res.flags[:10]:
        lines.append(f"- {f.rule_id} ({f.title}, {f.direction}) from {f.start_ts.isoformat()} to "
                     f"{f.end_ts.isoformat()}")
    for e in res.spec_events[:5]:
        lines.append(f"- {e.kind} (limit {e.limit:g}{unit}, peak {e.peak:g}{unit}) from {e.start_ts.isoformat()}")
    if res.limits:
        lines.append(f"Control limits: centre {res.limits.center:g}{unit}, UCL {res.limits.ucl:g}, "
                     f"LCL {res.limits.lcl:g}.")
    lines.append("Using only this machine's manuals and similar past work orders, give a short note on likely "
                 "causes, citing the manual page or work order for each. If the sources do not cover it, say so. "
                 "Do not say whether any part is compatible or safe to install.")
    return "\n".join(lines)


@router.post("/process/parameters/{parameter_id}/explain", response_model=ExplainOut)
def explain_process_drift(parameter_id: UUID, llm=Depends(llm_or_none),
                          principal=Depends(require("ai:use"))) -> ExplainOut:
    from store import process_params

    with tenant_db(principal) as s:
        p = process_params.get_parameter(s, parameter_id)
        res, _ = _analyze(s, p)
    if not res.flags and not res.spec_events:
        return ExplainOut(available=False, label=AI_LABEL, reason="No drift flagged for this parameter.")
    if not _has_source_tools(assistant_tools()):
        return ExplainOut(available=False, label=AI_LABEL,
                          reason="The assistant has no tools for this machine's manuals and work orders yet.")
    if llm is None:
        return ExplainOut(available=False, label=AI_LABEL, reason=why_no_ai("No AI provider is configured."))
    from ai.features.copilot import PlantContext
    from ai.features.copilot import answer as copilot_answer

    ans = copilot_answer(llm, _question(p, res), PlantContext())
    return ExplainOut(available=True, label=AI_LABEL, text=ans.text, citations=[str(c) for c in ans.citations])


__all__ = ["router"]
