"""Input checks (brief 153): catch a wrong entry before it bends MTTR and the impact number.

POST /lines/{id}/input-checks                   before saving: a form sends the stops, readings or counts it is about
                                                to save; the fixed rules compare them with the line's own history and
                                                say what looks unusual ("This looks unusual: 900 min is longer than
                                                any stop on this line (max 210). Save anyway or fix it."). Writes
                                                nothing and blocks nothing: the person decides.
GET  /lines/{id}/input-checks/imports           the imports that put rows on the line (stop and count tables, MES
                                                files, work orders, process data), newest first (paged)
GET  /lines/{id}/input-checks/imports/{kind}/{import_id}
                                                after an import: the flagged rows, each with its rules and numbers
                                                and what a person decided (keep / fix / exclude)
POST /input-checks/decisions                    keep, fix (corrects our copy, keeps old and new value) or exclude
GET  /lines/{id}/input-checks/excluded          rows a person excluded: the impact number (brief 140) leaves them
                                                out and counts them in its checks

Every flag comes from ``rules.input_checks`` (fixed rules, no LLM) and names its rule, the numbers and the source.
Read-only toward PLCs, MES, historians and CMMS: decisions change only our copy of an export.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from rules import input_checks as ic

from ..db import tenant_db
from ..deps import require

log = logging.getLogger("api.input_checks")
router = APIRouter(tags=["input-checks"])

MAX_ENTRIES = 500                 # per before-save call: one form, or one pasted batch
MAX_ROWS_SHOWN = 1000             # flagged rows returned for one import
STOP_HISTORY_DAYS = 365

RecordKind = Literal["stop", "count", "reading", "work_order"]
ImportKind = Literal["mes", "work_orders", "process"]
DecisionName = Literal["keep", "fix", "exclude"]
RuleName = Literal["stop_too_long", "stop_overlap", "stop_other_line", "reading_outlier", "reading_physical",
                   "count_above_rated", "end_before_start"]


# ---- schemas ---------------------------------------------------------------------------------------------

class InputChecksStopIn(BaseModel):
    ref: Optional[str] = Field(None, max_length=80, description="the form's own id for the row; echoed back")
    machine_id: Optional[UUID] = None
    start: datetime
    end: Optional[datetime] = None
    minutes: Optional[float] = Field(None, ge=-100000, le=1000000, description="duration, when no end is given")


class InputChecksReadingIn(BaseModel):
    ref: Optional[str] = Field(None, max_length=80)
    parameter_id: UUID
    ts: datetime
    value: float = Field(allow_inf_nan=False)


class InputChecksCountIn(BaseModel):
    ref: Optional[str] = Field(None, max_length=80)
    machine_id: Optional[UUID] = None
    start: datetime
    end: datetime
    good: int = Field(ge=0, le=100_000_000)
    scrap: int = Field(0, ge=0, le=100_000_000)
    ideal_cycle_seconds: Optional[float] = Field(None, gt=0, le=86400)


class InputChecksRequest(BaseModel):
    stops: list[InputChecksStopIn] = []
    readings: list[InputChecksReadingIn] = []
    counts: list[InputChecksCountIn] = []

    @model_validator(mode="after")
    def _bounded(self) -> "InputChecksRequest":
        n = len(self.stops) + len(self.readings) + len(self.counts)
        if n > MAX_ENTRIES:
            raise ValueError(f"at most {MAX_ENTRIES} entries per check")
        return self


class InputChecksFlagOut(BaseModel):
    ref: str
    kind: Literal["stop", "reading", "count"]
    rule: RuleName
    rule_label: str
    message: str = Field(description="which numbers were compared, in a plain sentence")
    before_save: str = Field(description="'This looks unusual: ... Save anyway or fix it.'")
    numbers: dict[str, Any]
    source: str


class InputChecksResult(BaseModel):
    line_id: UUID
    checked: int
    flags: list[InputChecksFlagOut]
    notes: list[str]
    blocking: bool = Field(False, description="always false: a flag never blocks a save")
    method: str = ic.METHOD_VERSION


class InputChecksDecisionOut(BaseModel):
    id: UUID
    record_kind: RecordKind
    record_id: str
    decision: DecisionName
    rules: list[str]
    old_value: Optional[float] = None
    new_value: Optional[float] = None
    note: Optional[str] = None
    decided_at: str


class InputChecksRowOut(BaseModel):
    record_kind: RecordKind
    record_id: str
    source_row: Optional[int]
    label: str
    value: Optional[float] = Field(None, description="what a fix corrects: stop minutes, count, reading value or "
                                                     "work-order downtime minutes")
    value_unit: str
    flags: list[InputChecksFlagOut]
    decision: Optional[InputChecksDecisionOut] = None


class InputChecksDecisionCounts(BaseModel):
    undecided: int = 0
    keep: int = 0
    fix: int = 0
    exclude: int = 0


class InputChecksImportOut(BaseModel):
    kind: ImportKind
    import_id: UUID
    filename: str
    detail: str
    line_id: UUID
    line: str
    checked: int
    flagged: int
    rows: list[InputChecksRowOut]
    truncated: bool = False
    rows_total: Optional[int] = None    # rows in the import; above `checked` only if the safety cap was hit
    decisions: InputChecksDecisionCounts
    notes: list[str]
    method: str = ic.METHOD_VERSION


class InputChecksImportItem(BaseModel):
    kind: ImportKind
    import_id: UUID
    filename: str
    detail: str
    created_at: str
    rows: int


class InputChecksImportPage(BaseModel):
    items: list[InputChecksImportItem]
    next_cursor: Optional[str] = None


class InputChecksDecisionIn(BaseModel):
    record_kind: RecordKind
    record_id: str = Field(min_length=1, max_length=120)
    decision: DecisionName
    value: Optional[float] = Field(None, allow_inf_nan=False, description="the corrected value; only for a fix")
    rules: list[RuleName] = Field([], max_length=10)
    note: Optional[str] = Field(None, max_length=500)
    import_kind: Optional[ImportKind] = None
    import_id: Optional[UUID] = None


class InputChecksExcludedOut(BaseModel):
    line_id: UUID
    stops: int
    stop_ids: list[UUID]
    note: str


# ---- shaping ---------------------------------------------------------------------------------------------

def _flag_out(f: ic.InputFlag) -> InputChecksFlagOut:
    return InputChecksFlagOut(ref=f.ref, kind=f.kind, rule=f.rule, rule_label=f.rule_label,  # type: ignore[arg-type]
                              message=f.message, before_save=ic.before_save_text(f), numbers=f.numbers,
                              source=f.source)


def _decision_out(d: Any) -> InputChecksDecisionOut:
    return InputChecksDecisionOut(id=d.id, record_kind=d.record_kind, record_id=d.record_id, decision=d.decision,
                                  rules=d.rules, old_value=d.old_value, new_value=d.new_value, note=d.note,
                                  decided_at=d.decided_at.isoformat())


def _utc(t: datetime) -> datetime:
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def _hist_stops(rows: Any) -> list[ic.HistoryStop]:
    return [ic.HistoryStop(ref=str(r.id), machine=str(r.machine_id) if r.machine_id else None, start=r.started_at,
                           end=r.ended_at, label=f"row {r.source_row}" if r.source_row else None) for r in rows]


# ---- before saving ---------------------------------------------------------------------------------------

def check_entries(s: Any, line_id: UUID, body: InputChecksRequest) -> InputChecksResult:
    from store import input_checks as repo

    line = repo.line_name(s, line_id)
    reports = []
    if body.stops:
        stops = []
        mids = [x.machine_id for x in body.stops if x.machine_id]
        info = repo.machines(s, mids)
        for i, x in enumerate(body.stops):
            end = x.end if x.end is not None else (x.start + timedelta(minutes=x.minutes)
                                                   if x.minutes is not None else None)
            m = info.get(x.machine_id) if x.machine_id else None
            if x.machine_id and m is None:
                raise HTTPException(404, f"machine {x.machine_id} not found")
            stops.append(ic.StopIn(ref=x.ref or f"stop-{i + 1}", start=x.start, end=end,
                                   machine=str(x.machine_id) if x.machine_id else None,
                                   machine_name=m.name if m else None,
                                   machine_line_id=str(m.line_id) if m else None, machine_line=m.line if m else None))
        lo = min(_utc(x.start) for x in body.stops) - timedelta(days=STOP_HISTORY_DAYS)
        hi = max(_utc(x.start) for x in body.stops) + timedelta(days=2)
        reports.append(ic.check_stops(stops, line_id=str(line_id), line=line,
                                      history=_hist_stops(repo.stop_history(s, line_id, lo, hi))))
    if body.readings:
        params = repo.parameters(s, list({x.parameter_id for x in body.readings}))
        hist: dict[str, ic.ParameterHistory] = {}
        readings = []
        for i, x in enumerate(body.readings):
            p = params.get(x.parameter_id)
            if p is None:
                raise HTTPException(404, f"process parameter {x.parameter_id} not found")
            key = str(x.parameter_id)
            readings.append(ic.ReadingIn(ref=x.ref or f"reading-{i + 1}", parameter=key, ts=x.ts, value=x.value,
                                         unit=p.unit))
        for pid, p in params.items():
            newest = max(_utc(x.ts) for x in body.readings if x.parameter_id == pid)
            vals = repo.parameter_history(s, pid, newest - timedelta(days=ic.READING_WINDOW_DAYS), newest)
            hist[str(pid)] = ic.ParameterHistory(parameter=str(pid), unit=p.unit,
                                                 values=[ic.HistoryReading(t, v) for t, v in vals])
        rep = ic.check_readings(readings, hist)
        names = {str(pid): p.name for pid, p in params.items()}
        reports.append(_rename(rep, names))
    if body.counts:
        mids = [x.machine_id for x in body.counts if x.machine_id]
        rated = {str(k): v for k, v in repo.rated_cycles(s, mids).items()}
        counts = [ic.CountIn(ref=x.ref or f"count-{i + 1}", machine=str(x.machine_id) if x.machine_id else None,
                             start=x.start, end=x.end, count=x.good + x.scrap,
                             ideal_cycle_seconds=x.ideal_cycle_seconds) for i, x in enumerate(body.counts)]
        reports.append(ic.check_counts(counts, rated_cycle_seconds=rated))
    rep = ic.merge(*reports) if reports else ic.CheckReport(checked=0)
    return InputChecksResult(line_id=line_id, checked=rep.checked, flags=[_flag_out(f) for f in rep.flags],
                             notes=rep.notes)


def _rename(rep: ic.CheckReport, names: dict[str, str]) -> ic.CheckReport:
    """Parameters are keyed by id for the rule; people read their names."""
    def fix(t: str) -> str:
        for k, v in names.items():
            t = t.replace(k, v)
        return t
    flags = [ic.InputFlag(f.ref, f.kind, f.rule, fix(f.message), {**f.numbers}, f.source) for f in rep.flags]
    return ic.CheckReport(checked=rep.checked, flags=flags, notes=[fix(n) for n in rep.notes])


# ---- after an import -------------------------------------------------------------------------------------

def check_import(s: Any, line_id: UUID, kind: str, import_id: UUID) -> InputChecksImportOut:
    from store import input_checks as repo

    line = repo.line_name(s, line_id)
    filename, detail, _ = repo.import_info(s, kind, import_id)
    rows_out: list[InputChecksRowOut] = []
    notes: list[str] = []
    checked = 0
    rows_total: Optional[int] = None
    if kind == "mes" and detail == "downtime":
        read = repo.import_stops(s, import_id)
        rows_total = getattr(read, "rows_total", None)
        if getattr(read, "truncated", False):
            notes.append(read.summary)
        got = [r for r in read if r.line_id == line_id and not r.planned]
        checked = len(got)
        if got:
            starts = [_utc(r.started_at) for r in got]
            hist = repo.stop_history(s, line_id, min(starts) - timedelta(days=STOP_HISTORY_DAYS),
                                     max(starts) + timedelta(days=2))
            named = repo.machines_named(s, [r.machine_ref for r in got if r.machine_id is None and r.machine_ref])
            stops = []
            for r in got:
                other = None
                if r.machine_id is None and r.machine_ref:
                    cands = named.get(r.machine_ref.strip().lower(), [])
                    if cands and all(c.line_id != line_id for c in cands):
                        other = cands[0]
                stops.append(ic.StopIn(ref=str(r.id), start=r.started_at, end=r.ended_at,
                                       machine=str(r.machine_id) if r.machine_id else None,
                                       machine_name=other.name if other else None,
                                       machine_line_id=str(other.line_id) if other else None,
                                       machine_line=other.line if other else None,
                                       label=f"row {r.source_row}" if r.source_row else None))
            rep = ic.check_stops(stops, line_id=str(line_id), line=line, history=_hist_stops(hist))
            notes += rep.notes
            by = {str(r.id): r for r in got}
            rows_out = [InputChecksRowOut(record_kind="stop", record_id=ref, source_row=by[ref].source_row,
                                          label=f"{by[ref].machine_ref or 'Line'} · "
                                                f"{_utc(by[ref].started_at).strftime('%Y-%m-%d %H:%M')} UTC",
                                          value=round((by[ref].ended_at - by[ref].started_at).total_seconds() / 60, 1),
                                          value_unit="min", flags=[_flag_out(f) for f in rep.flags if f.ref == ref])
                        for ref in rep.flagged_refs]
    elif kind == "mes":
        read = repo.import_counts(s, import_id)
        rows_total = getattr(read, "rows_total", None)
        if getattr(read, "truncated", False):
            notes.append(read.summary)
        got = [r for r in read if r.line_id == line_id]
        checked = len(got)
        rated = {str(k): v for k, v in repo.rated_cycles(s, [r.machine_id for r in got if r.machine_id]).items()}
        counts = [ic.CountIn(ref=str(r.id), machine=str(r.machine_id) if r.machine_id else None, start=r.started_at,
                             end=r.ended_at, count=r.good + r.scrap, ideal_cycle_seconds=r.ideal_cycle_seconds)
                  for r in got]
        rep = ic.check_counts(counts, rated_cycle_seconds=rated)
        notes += rep.notes
        by = {str(r.id): r for r in got}
        rows_out = [InputChecksRowOut(record_kind="count", record_id=ref, source_row=by[ref].source_row,
                                      label=f"{_utc(by[ref].started_at).strftime('%Y-%m-%d %H:%M')} to "
                                            f"{_utc(by[ref].ended_at).strftime('%H:%M')} UTC",
                                      value=float(by[ref].good + by[ref].scrap), value_unit="parts",
                                      flags=[_flag_out(f) for f in rep.flags if f.ref == ref])
                    for ref in rep.flagged_refs]
    elif kind == "work_orders":
        got = [(w, lid) for w, lid in repo.import_work_orders(s, import_id) if lid == line_id]
        checked = len(got)
        stops, hist_wo = [], []
        for w, _ in got:
            if w.opened_at is None:
                continue
            end = None
            if w.closed_at is not None and w.closed_at < w.opened_at:
                end = w.closed_at
            elif w.downtime_minutes is not None:
                end = w.opened_at + timedelta(minutes=w.downtime_minutes)
                hist_wo.append(ic.HistoryStop(ref=str(w.id), machine=None, start=w.opened_at, end=end))
            stops.append(ic.StopIn(ref=str(w.id), start=w.opened_at, end=end, machine=None))
        if stops:
            starts = [_utc(x.start) for x in stops if x.start]
            hist = repo.stop_history(s, line_id, min(starts) - timedelta(days=STOP_HISTORY_DAYS),
                                     max(starts) + timedelta(days=2))
            line_hist = [ic.HistoryStop(ref=h.ref, machine=None, start=h.start, end=h.end) for h in _hist_stops(hist)]
            rep = ic.check_stops(stops, line_id=str(line_id), line=line, history=[*line_hist, *hist_wo])
            notes += rep.notes
            notes.append("Work orders are checked for downtime minutes and dates only: orders on one machine often "
                         "overlap for real, so overlaps are not flagged.")
            by = {str(w.id): w for w, _ in got}
            rows_out = [InputChecksRowOut(record_kind="work_order", record_id=ref, source_row=by[ref].source_row,
                                          label=f"{by[ref].external_id or 'Work order'} · "
                                                f"{_utc(by[ref].opened_at).strftime('%Y-%m-%d')}",  # type: ignore[arg-type]
                                          value=float(by[ref].downtime_minutes)
                                          if by[ref].downtime_minutes is not None else None,
                                          value_unit="min", flags=[_flag_out(f) for f in rep.flags if f.ref == ref])
                        for ref in rep.flagged_refs]
    else:
        got_r = repo.import_readings(s, import_id)
        info = repo.machines(s, list({r.machine_id for r in got_r}))
        got_r = [r for r in got_r if info.get(r.machine_id) and info[r.machine_id].line_id == line_id]
        checked = len(got_r)
        hist: dict[str, ic.ParameterHistory] = {}
        for pid in {r.parameter_id for r in got_r}:
            mine = [r for r in got_r if r.parameter_id == pid]
            newest = max(_utc(r.ts) for r in mine)
            vals = repo.parameter_history(s, pid, newest - timedelta(days=ic.READING_WINDOW_DAYS), newest)
            hist[mine[0].parameter] = ic.ParameterHistory(parameter=mine[0].parameter, unit=mine[0].unit,
                                                          values=[ic.HistoryReading(t, v) for t, v in vals])
        rep = ic.check_readings([ic.ReadingIn(ref=r.record_id, parameter=r.parameter, ts=r.ts, value=r.value,
                                              unit=r.unit) for r in got_r], hist)
        notes += rep.notes
        by = {r.record_id: r for r in got_r}
        rows_out = [InputChecksRowOut(record_kind="reading", record_id=ref, source_row=by[ref].source_row,
                                      label=f"{by[ref].parameter} · {_utc(by[ref].ts).strftime('%Y-%m-%d %H:%M')} UTC",
                                      value=by[ref].value, value_unit=by[ref].unit or "",
                                      flags=[_flag_out(f) for f in rep.flags if f.ref == ref])
                    for ref in rep.flagged_refs]
    flagged = len(rows_out)
    truncated = flagged > MAX_ROWS_SHOWN
    rows_out = rows_out[:MAX_ROWS_SHOWN]
    counts = InputChecksDecisionCounts()
    if rows_out:
        decided = repo.decisions_for(s, rows_out[0].record_kind, [r.record_id for r in rows_out])
        for r in rows_out:
            d = decided.get(r.record_id)
            r.decision = _decision_out(d) if d else None
            name = d.decision if d else "undecided"
            setattr(counts, name, getattr(counts, name) + 1)
    return InputChecksImportOut(kind=kind, import_id=import_id, filename=filename, detail=detail,  # type: ignore[arg-type]
                                line_id=line_id, line=line, checked=checked, flagged=flagged, rows=rows_out,
                                truncated=truncated, rows_total=rows_total, decisions=counts, notes=notes)


# ---- routes ----------------------------------------------------------------------------------------------

@router.post("/lines/{line_id}/input-checks", response_model=InputChecksResult)
def check_before_save(line_id: UUID, body: InputChecksRequest,
                      principal=Depends(require("plant:read"))) -> InputChecksResult:
    with tenant_db(principal) as s:
        out = check_entries(s, line_id, body)
    log.info("input_checks", extra={"event": "input_checks", "checked": out.checked, "flags": len(out.flags)})
    return out


@router.get("/lines/{line_id}/input-checks/imports", response_model=InputChecksImportPage)
def list_imports(line_id: UUID, cursor: Optional[str] = None, limit: int = Query(20, ge=1, le=100),
                 principal=Depends(require("plant:read"))) -> InputChecksImportPage:
    from store import input_checks as repo

    with tenant_db(principal) as s:
        page = repo.imports_for_line(s, line_id, cursor=cursor, limit=limit)
    return InputChecksImportPage(
        items=[InputChecksImportItem(kind=i.kind, import_id=i.id, filename=i.filename, detail=i.detail,
                                     created_at=i.created_at.isoformat(), rows=i.rows) for i in page.items],
        next_cursor=page.next_cursor)


@router.get("/lines/{line_id}/input-checks/imports/{kind}/{import_id}", response_model=InputChecksImportOut)
def import_flags(line_id: UUID, kind: ImportKind, import_id: UUID,
                 principal=Depends(require("plant:read"))) -> InputChecksImportOut:
    with tenant_db(principal) as s:
        out = check_import(s, line_id, kind, import_id)
    log.info("input_checks_import", extra={"event": "input_checks_import", "checked": out.checked,
                                           "flagged": out.flagged})
    return out


@router.post("/input-checks/decisions", response_model=InputChecksDecisionOut)
def decide(body: InputChecksDecisionIn, principal=Depends(require("plant:write"))) -> InputChecksDecisionOut:
    from store import input_checks as repo

    if (body.decision == "fix") != (body.value is not None):
        raise HTTPException(422, "a fix needs the corrected value; keep and exclude take none")
    with tenant_db(principal) as s:
        d = repo.decide(s, record_kind=body.record_kind, record_id=body.record_id, decision=body.decision,
                        rules=list(body.rules), value=body.value, note=body.note, import_kind=body.import_kind,
                        import_id=body.import_id)
    log.info("input_check_decision", extra={"event": "input_check_decision", "decision": body.decision,
                                            "record_kind": body.record_kind})
    return _decision_out(d)


@router.get("/lines/{line_id}/input-checks/excluded", response_model=InputChecksExcludedOut)
def excluded(line_id: UUID, principal=Depends(require("plant:read"))) -> InputChecksExcludedOut:
    from store import input_checks as repo

    with tenant_db(principal) as s:
        got = repo.excluded_stop_starts(s, line_id)
    return InputChecksExcludedOut(
        line_id=line_id, stops=len(got), stop_ids=[i for i, _ in got],
        note=(f"{len(got)} stop(s) excluded by a person after input checks: the impact number leaves them out and "
              "counts them in its checks."))
