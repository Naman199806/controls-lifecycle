"""Expected back-up time (brief 152): the moment a stop starts, say when the line usually runs again.

GET /back-up-time?line_id=&machine_id=&fault_code=&at=   the estimate for a stop on that machine with that fault
GET /back-up-time/incidents/{incident_id}                 the same for an incident (its machine, fault and start)

The number comes from ``rules.back_up_time.estimate_v2`` (brief 164, switched on in brief 167; a fixed rule: the
recency-weighted median of the line's own past stops that had ended, with a four-step labelled fallback and an upper
bound calibrated on the machine's recent stops, "8 in 10 within X"); this file only reads the history and shapes HTTP. The history is the
plant's stop log (``downtime_event``), else the stops found in CMMS work orders. Each past stop used comes back
with its date, minutes, what fixed it and a link to its record, so a person can check the number stop by stop.

Reads only: nothing is written to a PLC, MES or CMMS, and no LLM is called.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import back_up_time as bt
from rules import downtime
from store._sql import one_or_none, rows

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["back-up-time"])

TRUST_LABEL = "Rule estimate"
SOURCE_CITED = "This line's own past stops (rules.back_up_time)"
_FAULT_SQL = "upper(regexp_replace(btrim({col}), '\\s+', ' ', 'g'))"

Source = Literal["stop_log", "work_orders"]
Basis = Literal["machine_fault", "line_fault", "machine_any_fault", "line_any", "none"]


# ---- schemas ----------------------------------------------------------------------------------------

class BackUpTimeStop(BaseModel):
    ref: str = Field(description="Provenance: downtime_event:<id> or work_order:<id>")
    source: Source
    started_at: datetime
    minutes: float
    timing: str = Field(description="How the minutes were measured")
    machine_id: Optional[UUID]
    machine: Optional[str]
    fault_code: Optional[str]
    fixed_by: Optional[str] = Field(description="What fixed it, as recorded (incident fix or work-order text)")
    link: Optional[str] = Field(description="App path of the record")
    outlier: bool = Field(description="Far from the rest: kept in the numbers, marked")


class BackUpTimeTried(BaseModel):
    basis: Basis
    source: Source
    count: int


class BackUpTimeEstimate(BaseModel):
    line_id: UUID
    machine_id: Optional[UUID]
    machine: Optional[str]
    fault_code: Optional[str]
    incident_id: Optional[UUID] = None
    at: datetime = Field(description="The stop's start: only stops before it count")
    basis: Basis
    basis_label: str
    source: Optional[Source]
    source_label: Optional[str]
    count: int
    median_minutes: Optional[float] = Field(description="None when there is not enough history: never invented")
    p25_minutes: Optional[float]
    p75_minutes: Optional[float]
    upper_minutes: Optional[float] = Field(default=None, description='"8 in 10 stops like this were running again within" this')
    coverage_target: float = Field(default=bt.COVERAGE, description="The share of stops the upper bound is meant to cover")
    calibrated_on: int = Field(default=0, description="Past stops the upper bound was calibrated on (0: not calibrated yet)")
    short_share: Optional[float] = Field(default=None, description="Weighted share of the stops used that lasted under a minute")
    sentence: str
    outliers: int
    stops: list[BackUpTimeStop]
    tried: list[BackUpTimeTried] = Field(description="Every step of the fallback, with how many stops it found")
    notes: list[str]
    trust_label: str = TRUST_LABEL
    source_cited: str = SOURCE_CITED
    rule: str
    method_version: str
    method: str


# ---- reading the history ----------------------------------------------------------------------------

def get_back_up_now() -> datetime:
    """Overridable in tests."""
    return datetime.now(timezone.utc)


def _id(v: Any) -> Optional[str]:
    return None if v is None else str(v)


def _conds(alias: str, fault_col: str, machine_id: Optional[UUID], fault: Optional[str]) -> list[str]:
    """One SQL filter per fallback step the rule can take (each limited to the newest MAX_STOPS_V2): machine and
    fault, the fault on the line, the machine, then any stop of the line (brief 167)."""
    f = _FAULT_SQL.format(col=f"{alias}.{fault_col}")
    got = []
    if machine_id is not None and fault is not None:
        got.append(f"{alias}.machine_id = :m and {f} = :f")
    if fault is not None:
        got.append(f"{f} = :f")
    if machine_id is not None:
        got.append(f"{alias}.machine_id = :m")
    got.append("true")
    return got


def _once(stops: list[bt.PastStop], build: Any) -> list[bt.PastStop]:
    """One breakdown counts once, as ``rules.downtime`` counts it (brief 364): a record that falls wholly inside an
    earlier one on the same machine is not a second past stop. The others keep their own times."""
    timed = [x for x in stops if x.minutes is not None]
    keep = {d.id for d in build([SimpleNamespace(
        id=x.ref, line_id=None, machine_id=x.machine_id, machine=x.machine, planned=False, type="corrective",
        started_at=x.started_at, ended_at=x.started_at + timedelta(minutes=x.minutes), opened_at=x.started_at,
        closed_at=None, downtime_minutes=x.minutes, failure_code=x.fault_code, reason_code=x.fault_code,
        reason_text=None) for x in timed])}
    return [x for x in stops if x.minutes is None or x.ref in keep]


def _stop_log(s: Any, line_id: UUID, machine_id: Optional[UUID], fault: Optional[str],
              at: datetime) -> list[bt.PastStop]:
    seen: dict[str, bt.PastStop] = {}
    for cond in _conds("d", "reason_code", machine_id, fault):
        got = rows(s, "select d.id, d.machine_id, m.name as machine, d.reason_code, d.started_at, d.ended_at, "
                      "i.id as incident_id, i.fix_text from downtime_counted d left join machine m on m.id = d.machine_id "
                      "left join lateral (select x.id, x.fix_text from incident x where x.downtime_event_id = d.id "
                      "order by x.created_at, x.id limit 1) i on true "
                      "where (d.line_id = :l or m.line_id = :l) and not d.planned and not d.is_open "
                      f"and d.started_at >= :a and d.started_at < :b and {cond} "
                      "order by d.started_at desc, d.id desc limit :n",
                   l=line_id, m=machine_id, f=fault, a=at - timedelta(days=bt.WINDOW_DAYS), b=at, n=bt.MAX_STOPS_V2)
        for r in got:
            link = (f"/incidents/{r.incident_id}" if r.incident_id else
                    f"/machines/{r.machine_id}/downtime" if r.machine_id else None)
            seen.setdefault(str(r.id), bt.stop_log_stop(
                id=str(r.id), machine_id=_id(r.machine_id), machine=r.machine, started_at=r.started_at,
                ended_at=r.ended_at, fault_code=r.reason_code, fixed_by=r.fix_text, link=link))
    return _once(list(seen.values()), downtime.log_stops)


def _work_order_stops(s: Any, line_id: UUID, machine_id: Optional[UUID], fault: Optional[str],
                      at: datetime) -> list[bt.PastStop]:
    seen: dict[str, bt.PastStop] = {}
    for cond in _conds("w", "failure_code", machine_id, fault):
        got = rows(s, "select w.id, w.machine_id, m.name as machine, w.opened_at, w.closed_at, w.downtime_minutes, "
                      "w.wo_type, w.failure_code, w.description from work_order w join machine m on m.id = w.machine_id "
                      "where m.line_id = :l and w.opened_at >= :a and w.opened_at < :b "
                      "and (w.wo_type = 'corrective' or (coalesce(btrim(w.failure_code), '') <> '' "
                      "     and w.wo_type not in ('preventive', 'inspection'))) "
                      "and (w.downtime_minutes > 0 or w.closed_at >= w.opened_at) "
                      f"and {cond} order by w.opened_at desc, w.id desc limit :n",
                   l=line_id, m=machine_id, f=fault, a=at - timedelta(days=bt.WINDOW_DAYS), b=at, n=bt.MAX_STOPS_V2)
        for r in got:
            stop = bt.work_order_stop(
                id=str(r.id), machine_id=_id(r.machine_id), machine=r.machine, opened_at=r.opened_at,
                closed_at=r.closed_at, downtime_minutes=r.downtime_minutes, wo_type=r.wo_type,
                failure_code=r.failure_code, description=r.description, link=f"/machines/{r.machine_id}/work-orders")
            if stop is not None:
                seen.setdefault(str(r.id), stop)
    return _once(list(seen.values()), downtime.order_stops)


def _out(e: bt.EstimateV2, *, line_id: UUID, machine_id: Optional[UUID], machine: Optional[str],
         fault_code: Optional[str], at: datetime, incident_id: Optional[UUID] = None) -> BackUpTimeEstimate:
    def r(v: Optional[float]) -> Optional[float]:
        return None if v is None else round(v, 1)
    return BackUpTimeEstimate(
        line_id=line_id, machine_id=machine_id, machine=machine, fault_code=fault_code, incident_id=incident_id,
        at=at, basis=e.basis, basis_label=e.basis_label, source=e.source, source_label=e.source_label,
        count=e.count, median_minutes=r(e.median_minutes), p25_minutes=r(e.p25_minutes),
        p75_minutes=r(e.p75_minutes), upper_minutes=r(e.upper_minutes), coverage_target=e.coverage_target,
        calibrated_on=e.calibrated_on, short_share=None if e.short_share is None else round(e.short_share, 3),
        sentence=e.sentence, outliers=e.outliers,
        stops=[BackUpTimeStop(ref=s.ref, source=s.source, started_at=s.started_at, minutes=round(s.minutes or 0.0, 1),
                              timing=s.timing, machine_id=UUID(s.machine_id) if s.machine_id else None,
                              machine=s.machine, fault_code=s.fault_code, fixed_by=s.fixed_by, link=s.link,
                              outlier=s.outlier) for s in e.used],
        tried=[BackUpTimeTried(basis=t.basis, source=t.source, count=t.count) for t in e.tried],
        notes=list(e.notes), rule=e.rule, method_version=e.method_version, method=e.method)


def estimate_for(s: Any, *, line_id: UUID, machine_id: Optional[UUID], fault_code: Optional[str], at: datetime,
                 incident_id: Optional[UUID] = None) -> BackUpTimeEstimate:
    """Read the line's history and run the rule. 404 for a line the caller cannot see (RLS)."""
    if one_or_none(s, "select id from line where id = :l", l=line_id) is None:
        raise HTTPException(404, "Line not found")
    machine = None
    if machine_id is not None:
        m = one_or_none(s, "select name, line_id from machine where id = :m", m=machine_id)
        if m is None:
            raise HTTPException(404, "Machine not found")
        if m.line_id != line_id:
            raise HTTPException(422, "That machine is not on this line")
        machine = m.name
    fault = bt.fault_key(fault_code)
    e = bt.estimate_v2(machine_id=_id(machine_id), fault_code=fault, at=at,
                    stop_log=_stop_log(s, line_id, machine_id, fault, at),
                    work_order_stops=_work_order_stops(s, line_id, machine_id, fault, at))
    return _out(e, line_id=line_id, machine_id=machine_id, machine=machine, fault_code=fault_code, at=at,
                incident_id=incident_id)


# ---- routes -----------------------------------------------------------------------------------------

@router.get("/back-up-time", response_model=BackUpTimeEstimate)
def back_up_time(line_id: UUID,
                 machine_id: Optional[UUID] = Query(default=None, description="The stopped machine"),
                 fault_code: Optional[str] = Query(default=None, max_length=120),
                 at: Optional[datetime] = Query(default=None, description="When the stop started (default: now)"),
                 principal=Depends(require("plant:read")),
                 now: datetime = Depends(get_back_up_now)) -> BackUpTimeEstimate:
    when = at or now
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    with tenant_db(principal) as s:
        return estimate_for(s, line_id=line_id, machine_id=machine_id, fault_code=fault_code, at=when)


@router.get("/back-up-time/incidents/{incident_id}", response_model=BackUpTimeEstimate)
def back_up_time_for_incident(incident_id: UUID,
                              principal=Depends(require("plant:read"))) -> BackUpTimeEstimate:
    with tenant_db(principal) as s:
        i = one_or_none(s, "select i.machine_id, coalesce(m.line_id, i.line_id) as line_id, i.fault_code, "
                           "i.started_at from incident i left join machine m on m.id = i.machine_id where i.id = :i",
                        i=incident_id)
        if i is None:
            raise HTTPException(404, "Incident not found")
        if i.line_id is None:
            raise HTTPException(422, "This incident has no line or machine, so there is no line history to use")
        return estimate_for(s, line_id=i.line_id, machine_id=i.machine_id, fault_code=i.fault_code,
                            at=i.started_at, incident_id=incident_id)
