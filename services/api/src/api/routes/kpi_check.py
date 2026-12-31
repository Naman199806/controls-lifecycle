"""KPI check (brief 161): every shift, the plant's own KPI next to Racklore's, with the inputs and formulas.

GET /lines/{id}/kpi-check?from=&to=     one entry per production period starting in [from, to): plant value,
                                        Racklore value (rules.kpi.oee), difference in points, within 2 points,
                                        stops logged, coverage warning, inputs and formulas; a summary per KPI;
                                        and plain words on what is independent for this import.

Our live number next to theirs (brief 369), a shift at a time:

GET  /lines/{id}/kpi-check/shifts?from=&to=   each ended shift of the line's calendar: our numbers from the live
                                              connection beside the plant's (export or typed), the difference split
                                              into causes, the verdict against the agreed limits, notes
POST /lines/{id}/kpi-check/theirs             a named person types the plant's numbers for one shift
POST /lines/{id}/kpi-check/limits             the limits agreed with the plant (kept with the line's pilot)
POST /lines/{id}/kpi-check/method             how the plant says it counts
POST /lines/{id}/kpi-check/notes              why a difference is right or wrong (changes no number)

Does it add up (brief 379), one machine and one shift:

GET  /lines/{id}/kpi-check/adds-up?machine_id=&shift_start=   the counter at the start and the end as read, the
                                              difference, our parts, and what lies between them (changes no number)

Read-only toward plant systems: it reads imported MES exports and live-connection rows (store) and computes with fixed
rules (rules.kpi_check). No LLM.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from rules.kpi_check import ShiftComparison, ShiftSummary

from ..db import tenant_db
from ..schemas.parts_not_read import PartsNotReadOut
from ..deps import require

router = APIRouter(tags=["kpis"])

DEFAULT_DAYS = 92
MAX_DAYS = 366

KpiName = Literal["availability", "performance", "quality", "oee"]
KPI_LABELS = {"availability": "Availability", "performance": "Performance", "quality": "Quality", "oee": "OEE"}
Basis = Literal["rated", "derived", "mixed", "unknown"]


# ---- schemas ------------------------------------------------------------------------------------------------

class KpiCheckValue(BaseModel):
    kpi: KpiName
    plant: Optional[float] = Field(description="What the plant's own system reported (0 to 1); null if not imported")
    racklore: Optional[float] = Field(description="Racklore's value from the imported counts and stop log")
    difference_points: Optional[float] = Field(description="(Racklore - plant) x 100, in percentage points")
    within_tolerance: Optional[bool] = Field(description="Within the tolerance (2 points); null if a side is missing")


class KpiCheckInputs(BaseModel):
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


class KpiCheckShift(BaseModel):
    key: str
    label: str
    start: datetime
    end: datetime
    values: list[KpiCheckValue] = Field(description="One per KPI: availability, performance, quality, OEE")
    misses: list[KpiName] = Field(description="KPIs more than the tolerance apart on this shift")
    stops_logged: int
    first_stop: Optional[datetime]
    last_stop_end: Optional[datetime]
    coverage_warning: Optional[str]
    ideal_cycle_basis: Optional[Literal["rated", "derived"]]
    inputs: KpiCheckInputs
    formula: dict[str, str] = Field(description="Each KPI's formula with this shift's numbers filled in")
    warnings: list[str]
    ref: str = Field(description="Where the counts came from (file and row)")


class KpiCheckTile(BaseModel):
    kpi: KpiName
    label: str
    compared: int = Field(description="Shifts with both a plant and a Racklore value")
    within: int
    share_within: Optional[float]
    max_abs_difference_points: Optional[float]
    coverage_warnings: int


class KpiCheckIndependence(BaseModel):
    availability: str
    performance: str
    quality: str


class KpiCheckRef(BaseModel):
    id: UUID
    name: str


class KpiCheckWindow(BaseModel):
    start: datetime
    end: datetime


class KpiCheckData(BaseModel):
    runs: int
    events: int


class KpiCheckOut(BaseModel):
    line: KpiCheckRef
    window: KpiCheckWindow
    has_plant_values: bool = Field(description="False when the import carries no plant-reported KPIs")
    tolerance_points: float
    normal_period_minutes: Optional[float] = Field(description="Median planned production time of these shifts")
    tiles: list[KpiCheckTile]
    shifts: list[KpiCheckShift]
    ideal_cycle_basis: Basis
    independence: KpiCheckIndependence
    notes: list[str]
    data: KpiCheckData
    source: str


# ---- helpers ------------------------------------------------------------------------------------------------

def _when(text: Optional[str], name: str) -> Optional[datetime]:
    if not text:
        return None
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"{name} must be an ISO 8601 date or date-time") from None
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def _window(frm: Optional[str], to: Optional[str]) -> tuple[datetime, datetime]:
    end = _when(to, "to") or datetime.now(timezone.utc)
    start = _when(frm, "from") or end - timedelta(days=DEFAULT_DAYS)
    if end <= start:
        raise HTTPException(422, "to must be after from")
    if end - start > timedelta(days=MAX_DAYS):
        raise HTTPException(422, f"at most {MAX_DAYS} days at a time")
    return start, end


def _label(r: Any) -> str:
    day = r.started_at.astimezone(timezone.utc).date().isoformat()
    return f"{day} · {r.shift}" if r.shift else day


def _basis(bases: set[str]) -> Basis:
    if not bases:
        return "unknown"
    if len(bases) > 1:
        return "mixed"
    return next(iter(bases))  # type: ignore[return-value]


def check_line(runs: list[Any], events: list[Any]):
    """The rule's answer for stored runs and stops (kept separate so the proof script can call the same code)."""
    from rules.kpi import Period, Stop
    from rules.kpi_check import CheckPeriod, PlantKpis, kpi_check

    periods = [CheckPeriod(
        period=Period(line_id=str(r.line_id) if r.line_id else None,
                      machine_id=str(r.machine_id) if r.machine_id else None, shift=r.shift,
                      start=r.started_at, end=r.ended_at, good=r.good, scrap=r.scrap,
                      ideal_cycle_seconds=r.ideal_cycle_seconds, ref=f"{r.source_file} row {r.source_row}"),
        label=_label(r),
        plant=PlantKpis(availability=getattr(r, "plant_availability", None),
                        performance=getattr(r, "plant_performance", None),
                        quality=getattr(r, "plant_quality", None), oee=getattr(r, "plant_oee", None)),
        ideal_cycle_basis=getattr(r, "ideal_cycle_basis", None)) for r in runs]
    stops = [Stop(line_id=str(e.line_id) if e.line_id else None,
                  machine_id=str(e.machine_id) if e.machine_id else None, start=e.started_at, end=e.ended_at,
                  planned=e.planned, oee_loss=getattr(e, "oee_loss", None), reason_code=e.reason_code,
                  reason_text=e.reason_text, ref=f"{e.source_file} row {e.source_row}") for e in events]
    return periods, kpi_check(periods, stops)


# ---- route --------------------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/kpi-check", response_model=KpiCheckOut)
def line_kpi_check(line_id: UUID,
                   frm: Optional[str] = Query(default=None, alias="from",
                                              description="Start (ISO 8601, UTC); default 92 days before to"),
                   to: Optional[str] = Query(default=None, description="End (ISO 8601, UTC); default now"),
                   principal=Depends(require("plant:read"))) -> KpiCheckOut:
    import store
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet (see PR notes)
    from rules.kpi_check import independence

    start, end = _window(frm, to)
    with tenant_db(principal) as s:
        runs = kpi_store.runs_for_line(s, line_id, start, end, export_only=True)     # 404 for another tenant's line
        last = max((r.ended_at for r in runs), default=end)
        events = kpi_store.events_for_line(s, line_id, start, max(last, end), export_only=True) if runs else []
        name = kpi_store.line_names(s, [line_id]).get(line_id) or store.lines.get(s, line_id).name
    periods, chk = check_line(runs, events)
    bases = {p.ideal_cycle_basis for p in periods if p.ideal_cycle_basis}
    by_key: dict[str, list[KpiCheckValue]] = {}
    for row in chk.rows:
        by_key.setdefault(row.period_key, []).append(KpiCheckValue(
            kpi=row.kpi, plant=row.plant, racklore=row.racklore, difference_points=row.difference_points,
            within_tolerance=row.within_tolerance))
    shifts = [KpiCheckShift(
        key=d.key, label=d.label, start=d.start, end=d.end, values=by_key[d.key],
        misses=[v.kpi for v in by_key[d.key] if v.within_tolerance is False], stops_logged=d.stops_logged,
        first_stop=d.first_stop, last_stop_end=d.last_stop_end, coverage_warning=d.coverage_warning,
        ideal_cycle_basis=d.ideal_cycle_basis if d.ideal_cycle_basis in ("rated", "derived") else None,  # type: ignore[arg-type]
        inputs=KpiCheckInputs(**d.inputs.model_dump()), formula=d.formula, warnings=d.warnings, ref=d.ref)
        for d in chk.periods]
    notes: list[str] = []
    if not runs:
        notes.append("No production counts for this line in this range: import the plant's per-shift counts first.")
    elif not chk.has_plant_values:
        notes.append("This import has no plant-reported KPIs, so there is nothing to compare against: showing "
                     "Racklore's values with their formulas only. Add availability, performance, quality or OEE "
                     "columns to the counts export to check them.")
    if len(runs) >= getattr(kpi_store, "MAX_READ", 50_000):
        notes.append(f"Checked the first {len(runs)} shifts of this range; narrow the dates to see the rest.")
    warned = sum(1 for d in chk.periods if d.coverage_warning)
    if warned:
        notes.append(f"{warned} shift{'s' if warned != 1 else ''} may be missing stops for part of the period "
                     "(coverage warning): their availability may read too high.")
    return KpiCheckOut(
        line=KpiCheckRef(id=line_id, name=name), window=KpiCheckWindow(start=start, end=end),
        has_plant_values=chk.has_plant_values, tolerance_points=chk.tolerance_points,
        normal_period_minutes=chk.normal_period_minutes,
        tiles=[KpiCheckTile(kpi=k, label=KPI_LABELS[k], compared=t.compared, within=t.within,  # type: ignore[arg-type]
                            share_within=t.share_within, max_abs_difference_points=t.max_abs_difference_points,
                            coverage_warnings=t.coverage_warnings) for k, t in chk.summary.items()],
        shifts=shifts, ideal_cycle_basis=_basis(bases), independence=KpiCheckIndependence(**independence(bases)),
        notes=notes, data=KpiCheckData(runs=len(runs), events=len(events)), source=chk.source)


# ---- our live number next to theirs (brief 369) --------------------------------------------------------------

LIVE_DAYS = 14
LIVE_MAX_DAYS = 92
Metric = Literal["good", "rejects", "downtime_minutes", "stops", "availability", "oee"]


def get_now() -> datetime:          # overridden in tests
    return datetime.now(timezone.utc)


class LiveCheckNote(BaseModel):
    metric: Metric
    stance: Literal["right", "wrong"]
    reason: str
    name: str
    at: datetime


class LiveCheckShift(ShiftComparison):
    notes: list[LiveCheckNote] = Field(default_factory=list)
    parts_not_read: Optional[PartsNotReadOut] = Field(
        default=None, description="Of our good parts and rejects: those of this shift made while not read")


class LiveCheckLimitValues(BaseModel):
    """The largest difference that still counts as agreeing; availability and OEE in percentage points."""
    model_config = ConfigDict(extra="forbid")

    good: Optional[float] = Field(default=None, ge=0, le=1e9)
    rejects: Optional[float] = Field(default=None, ge=0, le=1e9)
    downtime_minutes: Optional[float] = Field(default=None, ge=0, le=1440)
    stops: Optional[float] = Field(default=None, ge=0, le=100_000)
    availability: Optional[float] = Field(default=None, ge=0, le=100)
    oee: Optional[float] = Field(default=None, ge=0, le=100)


class LiveCheckLimits(BaseModel):
    values: LiveCheckLimitValues
    agreed_by: str
    at: datetime


class LiveCheckMethodValues(BaseModel):
    model_config = ConfigDict(extra="forbid")

    planned_counted_as_downtime: bool = False
    short_stop_minutes: Optional[float] = Field(default=None, gt=0, le=120)
    count_machine_id: Optional[UUID] = None


class LiveCheckMethod(BaseModel):
    values: LiveCheckMethodValues
    agreed_by: str
    at: datetime


class LiveCheckMachine(BaseModel):
    id: UUID
    name: str


class LiveCheckOut(BaseModel):
    line: KpiCheckRef
    window: KpiCheckWindow
    time_zone: str
    shifts: list[LiveCheckShift] = Field(description="Ended shifts, newest first")
    summary: ShiftSummary
    limits: Optional[LiveCheckLimits] = Field(description="The limits that apply; null: none agreed, no verdict")
    earlier_limits: list[LiveCheckLimits] = Field(description="What they replaced, newest first")
    limits_agreed_after_start: bool = Field(description="The limits in force were entered after the pilot started")
    method: Optional[LiveCheckMethod]
    count_machine_id: Optional[UUID] = Field(description="The machine whose counter is the line's good and rejects")
    count_machines: list[LiveCheckMachine]
    has_pilot: bool
    missing: list[Literal["calendar", "live_data", "count_machine", "plant_numbers"]]


class LiveCheckTypedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shift_start: datetime = Field(description="Start of our shift these numbers are for")
    name: str = Field(min_length=1, max_length=120)
    good: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    rejects: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    downtime_minutes: Optional[float] = Field(default=None, ge=0, le=1440)
    stops: Optional[int] = Field(default=None, ge=0, le=100_000)
    availability: Optional[float] = Field(default=None, ge=0, le=100, description="Percent")
    oee: Optional[float] = Field(default=None, ge=0, le=200, description="Percent")
    ideal_cycle_seconds: Optional[float] = Field(default=None, gt=0, le=86_400)
    their_start: Optional[datetime] = None
    their_end: Optional[datetime] = None

    @model_validator(mode="after")
    def _something(self) -> "LiveCheckTypedIn":
        if all(getattr(self, k) is None for k in ("good", "rejects", "downtime_minutes", "stops", "availability", "oee")):
            raise ValueError("enter at least one of their numbers")
        a, b = self.their_start, self.their_end
        if (a is None) != (b is None) or (a is not None and not timedelta(0) < _utc(b) - _utc(a) <= timedelta(hours=24)):
            raise ValueError("their shift needs a start and an end after it, at most 24 hours later")
        return self


class LiveCheckLimitsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120, description="Who agreed them at the plant")
    values: LiveCheckLimitValues

    @model_validator(mode="after")
    def _something(self) -> "LiveCheckLimitsIn":
        if not self.values.model_dump(exclude_none=True):
            raise ValueError("set at least one limit")
        return self


class LiveCheckMethodIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    values: LiveCheckMethodValues


class LiveCheckNoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shift_start: datetime
    metric: Metric
    stance: Literal["right", "wrong"]
    reason: str = Field(min_length=1, max_length=1000)
    name: str = Field(min_length=1, max_length=120)


class AddsUpReading(BaseModel):
    at: datetime
    value: int


class AddsUpReason(BaseModel):
    kind: Literal["reset", "wrap", "not_read", "first_reading_late", "hours_differ"]
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    before: Optional[int] = None
    after: Optional[int] = None
    parts: int = Field(description="Our parts minus the counter's difference, from this cause alone")
    gave: Optional[int] = Field(default=None, description="The parts counted between the two readings")
    limit: Optional[int] = Field(default=None, description="The limit it started again after, or was near")
    why: Optional[Literal["by_hand", "not_near", "no_speed", "too_fast"]] = None


class AddsUpOut(BaseModel):
    machine_id: UUID
    machine_name: str
    start: datetime
    end: datetime
    time_zone: str
    status: Literal["adds_up", "explained", "differs", "cannot_say"]
    cannot_say: Optional[Literal["no_counter", "no_reading", "readings_removed", "two_counters"]] = None
    counter_start: Optional[AddsUpReading] = None
    counter_end: Optional[AddsUpReading] = None
    difference: Optional[int] = None
    parts: Optional[int] = Field(default=None, description="The parts in our numbers for this shift")
    parts_not_read: int = Field(default=0, description="Parts of this shift made while not read, not in `parts`")
    parts_not_read_at_least: bool = Field(default=False, description="A counter was reset while not read")
    reasons: list[AddsUpReason] = Field(default_factory=list)


@router.get("/lines/{line_id}/kpi-check/adds-up", response_model=AddsUpOut)
def adds_up(line_id: UUID, machine_id: UUID, shift_start: datetime,
            principal=Depends(require("plant:read")), now: datetime = Depends(get_now)) -> AddsUpOut:
    """The machine's counter at the start and the end of one ended shift, beside the parts in our numbers. Reads only."""
    import store
    from rules import shift as rs
    from rules import signals as sg
    from store import kpi_check as db

    from .connections import _configs, _corrected, _signals

    start = _utc(shift_start)
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)                                              # 404 for another company's line
        name = store.machines.get(s, machine_id)
        if str(name.line_id) != str(line_id):
            raise HTTPException(404, "that machine is not on this line")
        cal = _calendar(s, line_id)
        windows = [] if cal is None else rs.shift_windows(cal, start - timedelta(days=1), start + timedelta(days=1))
        shift = next((w for w in windows if w.start == start and w.end <= now), None)
        if shift is None:
            raise HTTPException(422, "shift_start must be the start of an ended shift of this line's calendar")
        out = AddsUpOut(machine_id=machine_id, machine_name=name.name, start=shift.start, end=shift.end,
                        time_zone=cal.tz, status="cannot_say")
        ours = [r.good for r in db.live_counts(s, line_id, shift.start, shift.end)
                if r.machine_id == str(machine_id) and shift.start <= r.started_at < shift.end]
        out.parts = sum(ours) if ours else None
        st = store.connections
        counters = []
        for conn in st.list_connections(s, line_id=line_id, limit=200).items:
            mine = {r.address: (str(r.machine_id), r.role) for r in st.get_map(s, conn.id)
                    if str(r.machine_id) == str(machine_id) and r.role == "good_count"}
            if mine:
                counters.append((conn, mine))
        if len(counters) != 1:
            out.cannot_say = "two_counters" if counters else "no_counter"
            return out
        conn, mine = counters[0]
        cs = _corrected(st, s, conn.id)
        held = conn.raw_removed_before
        if held is not None and (held if cs is st else cs.fix.apply(held)) > shift.start:
            out.cannot_say = "readings_removed"
            return out
        after = timedelta(microseconds=1)
        sigs = _signals(cs, s, conn.id, mine, shift.start + after, shift.end + after)
        config = next(m for m in _configs(cs.get_map(s, conn.id), conn.line_id)[0] if m.machine_id == str(machine_id))
        since = min((x.ts for x in sigs), default=shift.start)         # a gap before it can reach into the shift
        got = sg.add_up(sigs, shift.start, shift.end,
                        [(g.start, g.end) for g in cs.gaps_between(s, conn.id, min(since, shift.start), shift.end)],
                        counter=config.good_counter, ideal_cycle_seconds=config.ideal_cycle_seconds)
    if got.first is None or got.last is None:
        out.cannot_say = "no_reading"
        return out
    out.counter_start = AddsUpReading(at=got.first.at, value=got.first.value)
    out.counter_end = AddsUpReading(at=got.last.at, value=got.last.value)
    out.difference = got.difference
    out.parts = out.parts or 0
    out.parts_not_read, out.parts_not_read_at_least = got.not_read, got.not_read_at_least
    out.reasons = [AddsUpReason(**r.model_dump()) for r in got.reasons]
    if out.parts != got.counted:                  # the hours in our numbers are not (yet) what the readings give
        out.reasons.append(AddsUpReason(kind="hours_differ", parts=out.parts - got.counted))
        out.status = "differs"
    else:
        out.status = "adds_up" if out.parts + got.not_read == out.difference else "explained"
    return out


def _utc(t: datetime) -> datetime:
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def _calendar(s: Any, line_id: UUID):
    """The line's shift calendar as rules.shift takes it, or None."""
    import store
    from rules import shift as rs

    cal = store.shifts.get_calendar(s, line_id)
    if cal is None or not cal.shifts:
        return None

    def hm(v: Any) -> time:
        h, m = str(v).split(":")[:2]
        return time(int(h), int(m))

    c = rs.Calendar(tz=cal.tz, shifts=tuple(rs.ShiftDef(name=str(x["name"]), start=hm(x["start"]), end=hm(x["end"]))
                                            for x in cal.shifts))
    try:
        rs.validate_calendar(c)
    except rs.ShiftCalendarError:
        return None
    return c


def _recount(s: Any, line_id: UUID, machine_id: str, start: datetime, end: datetime) -> Optional[tuple[int, int]]:
    """Good and rejects the live connection counted on one machine in (start, end], from its raw counter readings.
    None when no reading of it is kept."""
    import store
    from rules import signals as sg

    from .connections import _configs, _corrected, _signals

    st = store.connections
    total = None
    for conn in st.list_connections(s, line_id=line_id, limit=200).items:
        cs = _corrected(st, s, conn.id)
        machines, addr = _configs(cs.get_map(s, conn.id), conn.line_id)
        mine = {a: m for a, m in addr.items() if m[0] == machine_id and m[1] in ("good_count", "reject_count")}
        if not mine:
            continue
        sigs = _signals(cs, s, conn.id, mine, start, end + timedelta(microseconds=1))
        if not sigs:
            continue
        gaps = [(g.start, g.end) for g in cs.gaps_between(s, conn.id, min(start, min(x.ts for x in sigs)), end)]
        got = sg.count_periods(sigs, [m for m in machines if m.machine_id == machine_id], [(start, end, None)], gaps)
        good, rejects = sum(c.good for c in got), sum(c.reject for c in got)
        total = (good, rejects) if total is None else (total[0] + good, total[1] + rejects)
    return total


def _ours_in(s: Any, line_id: UUID, machine_id: str, ours: tuple[int, int], w: Any,
             theirs: tuple[datetime, datetime]) -> Optional[tuple[int, int]]:
    """Our count over their window: ours over our window, less or plus the two edges that differ."""
    good, rejects = ours
    for a, b, sign in ((w.start, theirs[0], -1), (w.end, theirs[1], +1)):
        if abs((b - a).total_seconds()) < 60:
            continue
        got = _recount(s, line_id, machine_id, min(a, b), max(a, b))
        if got is None:
            return None
        direction = sign if b > a else -sign
        good, rejects = good + direction * got[0], rejects + direction * got[1]
    return max(good, 0), max(rejects, 0)


def _overlap(a: datetime, b: datetime, c: datetime, d: datetime) -> float:
    return max((min(b, d) - max(a, c)).total_seconds(), 0.0)


def _unread(s: Any, line_id: UUID, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    from store.not_read import line_not_read

    got = line_not_read(s, line_id, start, end)
    return [(datetime.fromisoformat(g["start"]), datetime.fromisoformat(g["end"])) for g in (got or {}).get("gaps", [])]


def _pilot_of(s: Any, line_id: UUID) -> Any:
    from store import pilot

    return pilot.pilot_for_line(s, line_id)


def compare_line(s: Any, line_id: UUID, start: datetime, end: datetime, *, now: datetime) -> LiveCheckOut:
    """Every ended shift starting in [start, end): each side read from its own rows, compared by rules.kpi_check."""
    import store
    from rules import shift as rs
    from rules import signals as sg
    from rules.kpi_check import (CmpStop, CountRow, OurShift, ShiftInput, TheirMethod, TheirShift, compare_shift,
                                 log_totals, summarize_shifts)
    from store import kpi_check as db

    name = store.lines.get(s, line_id).name                                      # 404 for another tenant's line
    pilot = _pilot_of(s, line_id)
    cal = _calendar(s, line_id)
    pad = timedelta(days=1)
    windows: list[Any] = []
    if cal is not None:
        windows = [w for w in rs.shift_windows(cal, start - pad, end + pad)]
    mine = [w for w in windows if start <= w.start < end and w.end <= now]
    lo, hi = start - pad, end + pad
    live = db.live_counts(s, line_id, lo, hi) if mine else []
    export = db.export_counts(s, line_id, lo, hi) if mine else []
    live_stops = db.live_stops(s, line_id, lo, hi) if mine else []
    log = db.export_stops(s, line_id, start - timedelta(days=7), end + timedelta(days=7)) if mine else []
    typed = {t.shift_start: t for t in db.typed_between(s, line_id, start, end)}
    notes = db.notes_between(s, line_id, start, end)
    limit_rows = [t for t in db.terms(s, line_id, "limits")]
    method_rows = db.terms(s, line_id, "method")
    method_values = LiveCheckMethodValues(**method_rows[0].body) if method_rows else LiveCheckMethodValues()
    method = TheirMethod(planned_counted_as_downtime=method_values.planned_counted_as_downtime,
                         short_stop_minutes=method_values.short_stop_minutes)
    limits = limit_rows[0].body if limit_rows else {}
    machines = {r.machine_id: r.machine_name or r.machine_id for r in live if r.machine_id}
    chosen = str(method_values.count_machine_id) if method_values.count_machine_id else None
    counting = chosen if chosen in machines else (next(iter(machines)) if len(machines) == 1 else None)
    source = "live connection" + "".join(
        f" · {c.endpoint_label}" for c in store.connections.list_connections(s, line_id=line_id, limit=5).items)
    unread = _unread(s, line_id, mine[0].start, max(w.end for w in mine)) if mine else []
    from store import kpis as kpi_store

    missed = [r for r in (kpi_store.unread_rows(s, line_id, lo, hi) if mine else []) if r.machine_id == counting]

    # the plant's export rows, each in the shift it overlaps most (a row over half outside every shift is in none)
    line_rows = [r for r in export if r.machine_id is None]
    theirs_rows = line_rows or [r for r in export if r.machine_id == counting]
    by_shift: dict[datetime, list[Any]] = {}
    for r in theirs_rows:
        best = max(windows, key=lambda w: _overlap(w.start, w.end, r.started_at, r.ended_at), default=None)
        if best and _overlap(best.start, best.end, r.started_at, r.ended_at) > (r.ended_at - r.started_at).total_seconds() / 2:
            by_shift.setdefault(best.start, []).append(r)

    out: list[LiveCheckShift] = []
    for w in mine:
        counts = [r for r in live if w.start <= r.started_at < w.end]
        counted = [r for r in counts if r.machine_id == counting]
        stops = tuple(CmpStop(start=e.started_at, end=e.ended_at, planned=e.planned, machine_id=e.machine_id,
                              reason=e.reason) for e in live_stops if e.ended_at > w.start and e.started_at < w.end)
        nr = sg.parts_not_read(missed, [(w.start, w.end)])
        read = (sum(r.good for r in counted), sum(r.scrap for r in counted))           # the parts in our hours
        ours = OurShift(
            present=bool(counts or stops),
            good=read[0] + (nr["good"] if nr else 0) if counted else None,
            rejects=read[1] + (nr["reject"] if nr else 0) if counted else None,
            held=tuple((datetime.fromisoformat(x["start"]), datetime.fromisoformat(x["end"]))
                       for x in (nr["stretches"] if nr else [])),
            ideal_cycle_seconds=counted[0].ideal_cycle_seconds if counted else None,
            stops=stops, unread=tuple((max(a, w.start), min(b, w.end)) for a, b in unread
                                      if b > w.start and a < w.end), source=source)
        rows = by_shift.get(w.start, [])
        entry = typed.get(w.start)
        values: dict[str, float] = {}
        sources: dict[str, str] = {}

        def put(metric: str, value: Optional[float], where: str) -> None:
            if value is not None:
                values[metric], sources[metric] = float(value), where

        window = (min(r.started_at for r in rows), max(r.ended_at for r in rows)) if rows else None
        cycle = None
        if rows:
            where = "export: " + ", ".join(sorted({f"{r.source_file} row {r.source_row}" for r in rows})[:4])
            put("good", sum(r.good for r in rows), where)
            put("rejects", sum(r.scrap for r in rows), where)
            cycles = {r.ideal_cycle_seconds for r in rows}
            cycle = next(iter(cycles)) if len(cycles) == 1 else None
            for metric, attr in (("availability", "plant_availability"), ("oee", "plant_oee")):
                got = [(getattr(r, attr), (r.ended_at - r.started_at).total_seconds()) for r in rows]
                if all(v is not None for v, _ in got):
                    put(metric, sum(v * d for v, d in got) / sum(d for _, d in got) * 100, where)
        their_window = window or (w.start, w.end)
        if entry and entry.typed.get("their_start"):
            their_window = (datetime.fromisoformat(entry.typed["their_start"]),
                            datetime.fromisoformat(entry.typed["their_end"]))
        near = [CmpStop(start=e.started_at, end=e.ended_at, planned=e.planned, machine_id=e.machine_id,
                        reason=e.reason) for e in log
                if e.ended_at > their_window[0] and e.started_at < their_window[1]]
        # their stop log covers this shift when it has a stop in it, or they gave this shift and it runs around it
        covered = bool(near) or (bool(rows or entry) and any(e.started_at < their_window[1] for e in log)
                                 and any(e.ended_at > their_window[0] for e in log))
        if covered and (rows or entry):
            where = "export: stop log" + "".join(f" {f}" for f in sorted({e.source_file for e in log if e.source_file})[:2])
            down, n = log_totals(near, *their_window)
            put("downtime_minutes", down, where)
            put("stops", n, where)
        if entry:
            where = f"typed by {entry.typed_by}, {entry.created_at.date().isoformat()}"
            for metric in ("good", "rejects", "downtime_minutes", "stops", "availability", "oee"):
                put(metric, entry.typed.get(metric), where)
            cycle = entry.typed.get("ideal_cycle_seconds") or cycle
        theirs = None
        if values:
            theirs = TheirShift(values=values, sources=sources, window=their_window,
                                stops=tuple(near) if covered else None, ideal_cycle_seconds=cycle,
                                rows=tuple(CountRow(r.started_at, r.ended_at, r.good, r.scrap) for r in rows))
        recount = None
        if theirs and ours.good is not None:
            recount = _ours_in(s, line_id, counting, read, w, their_window)
            if recount is not None:
                theirs_nr = sg.parts_not_read(missed, [their_window])
                if theirs_nr:
                    recount = (recount[0] + theirs_nr["good"], recount[1] + theirs_nr["reject"])
        got = compare_shift(ShiftInput(key=w.start.isoformat(), label=w.key, start=w.start, end=w.end, ours=ours,
                                       theirs=theirs, ours_in_their_window=recount), method=method, limits=limits)
        out.append(LiveCheckShift(**got.model_dump(), parts_not_read=nr, notes=[
            LiveCheckNote(metric=n.metric, stance=n.stance, reason=n.reason, name=n.noted_by, at=n.created_at)
            for n in notes if n.shift_start == w.start]))
    out.sort(key=lambda x: x.start, reverse=True)

    def shown(t: Any) -> LiveCheckLimits:
        return LiveCheckLimits(values=LiveCheckLimitValues(**t.body), agreed_by=t.agreed_by, at=t.created_at)

    missing: list[str] = []
    if cal is None:
        missing.append("calendar")
    elif mine and not (live or live_stops):
        missing.append("live_data")
    if len(machines) > 1 and counting is None:
        missing.append("count_machine")
    if mine and all(x.not_compared_reason == "no_plant_number" for x in out):
        missing.append("plant_numbers")
    return LiveCheckOut(
        line=KpiCheckRef(id=line_id, name=name), window=KpiCheckWindow(start=start, end=end),
        time_zone=cal.tz if cal else "UTC", shifts=out, summary=summarize_shifts(out),
        limits=shown(limit_rows[0]) if limit_rows else None, earlier_limits=[shown(t) for t in limit_rows[1:]],
        limits_agreed_after_start=bool(limit_rows and pilot and limit_rows[0].created_at.date() > pilot.start_date),
        method=LiveCheckMethod(values=method_values, agreed_by=method_rows[0].agreed_by, at=method_rows[0].created_at)
        if method_rows else None,
        count_machine_id=counting, count_machines=[LiveCheckMachine(id=k, name=v) for k, v in
                                                   sorted(machines.items(), key=lambda x: (x[1], x[0]))],
        has_pilot=pilot is not None, missing=missing)  # type: ignore[arg-type]


REPORT_METRICS = {"good": ("Good parts", "parts"), "rejects": ("Rejects", "parts"),
                  "downtime_minutes": ("Downtime", "min"), "stops": ("Stops", "stops"),
                  "availability": ("Availability", "points"), "oee": ("OEE", "points")}
REPORT_CAUSES = {"shift_start": "another shift start", "time_not_read": "time not read",
                 "planned": "planned stops counted differently", "short_stops": "short stops they leave out",
                 "ideal_cycle": "another ideal cycle time", "only_ours": "stops only we have",
                 "only_theirs": "stops only they have"}
REPORT_REASONS = {"no_plant_number": "no number from the plant", "no_live_data": "no live data",
                  "limited_number_missing": "a number with a limit is missing"}


def report_lines(check: LiveCheckOut) -> tuple[str, ...]:
    """The pilot report's section, in fixed sentences: shifts compared, how many were inside the limits, what the
    rest was. None when the line has no shift calendar (there are no shifts to speak of)."""
    s = check.summary
    if not s.shifts:
        return ()
    out = [f"{check.window.start.date().isoformat()} to {check.window.end.date().isoformat()}: {s.shifts} shifts, "
           f"{s.compared} compared, {s.not_compared} not compared."]
    if check.limits:
        v = check.limits.values.model_dump(exclude_none=True)
        agreed = ", ".join(f"{REPORT_METRICS[k][0]} {x:g} {REPORT_METRICS[k][1]}" for k, x in v.items())
        out.append(f"Limits agreed by {check.limits.agreed_by}, {check.limits.at.date().isoformat()}: {agreed}.")
        for old in check.earlier_limits[:3]:
            was = ", ".join(f"{REPORT_METRICS[k][0]} {x:g}" for k, x in
                            old.values.model_dump(exclude_none=True).items())
            out.append(f"The limits were changed. Before ({old.agreed_by}, {old.at.date().isoformat()}): {was}.")
        if check.limits_agreed_after_start:
            out.append("The limits in force were entered after the pilot started.")
        out.append(f"Inside the limits: {s.inside}. Outside: {s.outside}.")
    else:
        out.append("No limits were agreed with the plant, so no shift is called agreeing or not.")
    for reason, n in sorted(s.not_compared_reasons.items()):
        out.append(f"Not compared, {REPORT_REASONS[reason]}: {n}.")
    for metric in sorted(set(s.causes) | set(s.not_explained), key=list(REPORT_METRICS).index):
        label, unit = REPORT_METRICS[metric]
        bits = [f"{REPORT_CAUSES[c]} {x:g} {unit}" for c, x in sorted(s.causes.get(metric, {}).items())]
        if metric in s.not_explained:
            bits.append(f"not explained {s.not_explained[metric]:g} {unit}")
        if bits:
            out.append(f"{label} differences were: " + "; ".join(bits) + ".")
    return tuple(out)


def _live_window(frm: Optional[str], to: Optional[str], now: datetime) -> tuple[datetime, datetime]:
    end = _when(to, "to") or now
    start = _when(frm, "from") or end - timedelta(days=LIVE_DAYS)
    if end <= start:
        raise HTTPException(422, "to must be after from")
    if end - start > timedelta(days=LIVE_MAX_DAYS):
        raise HTTPException(422, f"at most {LIVE_MAX_DAYS} days at a time")
    return start, end


@router.get("/lines/{line_id}/kpi-check/shifts", response_model=LiveCheckOut)
def live_check(line_id: UUID,
               frm: Optional[str] = Query(default=None, alias="from",
                                          description="Start (ISO 8601, UTC); default 14 days before to"),
               to: Optional[str] = Query(default=None, description="End (ISO 8601, UTC); default now"),
               principal=Depends(require("plant:read")), now: datetime = Depends(get_now)) -> LiveCheckOut:
    start, end = _live_window(frm, to, now)
    with tenant_db(principal) as s:
        return compare_line(s, line_id, start, end, now=now)


@router.post("/lines/{line_id}/kpi-check/theirs", status_code=204, response_class=Response)
def type_theirs(line_id: UUID, body: LiveCheckTypedIn, principal=Depends(require("plant:write"))) -> Response:
    from store import kpi_check as db

    values = body.model_dump(exclude={"shift_start", "name"}, exclude_none=True)
    for k in ("their_start", "their_end"):
        if k in values:
            values[k] = _utc(values[k]).isoformat()
    with tenant_db(principal) as s:
        db.add_typed(s, line_id, _utc(body.shift_start), values, body.name.strip())
    return Response(status_code=204)


@router.post("/lines/{line_id}/kpi-check/limits", status_code=204, response_class=Response)
def set_limits(line_id: UUID, body: LiveCheckLimitsIn, principal=Depends(require("plant:write"))) -> Response:
    import store
    from store import kpi_check as db

    with tenant_db(principal) as s:
        store.lines.get(s, line_id)                                             # 404 for another tenant's line
        pilot = _pilot_of(s, line_id)
        if pilot is None:
            raise HTTPException(409, "The limits are kept with the line's pilot: start the pilot first")
        db.add_terms(s, line_id, "limits", body.values.model_dump(exclude_none=True), body.name.strip(), pilot.id)
    return Response(status_code=204)


@router.post("/lines/{line_id}/kpi-check/method", status_code=204, response_class=Response)
def set_method(line_id: UUID, body: LiveCheckMethodIn, principal=Depends(require("plant:write"))) -> Response:
    from store import kpi_check as db

    with tenant_db(principal) as s:
        db.add_terms(s, line_id, "method", body.values.model_dump(mode="json", exclude_none=True), body.name.strip())
    return Response(status_code=204)


@router.post("/lines/{line_id}/kpi-check/notes", status_code=204, response_class=Response)
def add_note(line_id: UUID, body: LiveCheckNoteIn, principal=Depends(require("plant:write"))) -> Response:
    from store import kpi_check as db

    with tenant_db(principal) as s:
        db.add_note(s, line_id, shift_start=_utc(body.shift_start), metric=body.metric, stance=body.stance,
                    reason=body.reason.strip(), noted_by=body.name.strip())
    return Response(status_code=204)


__all__ = ["LiveCheck", "check_line", "compare_line", "router"]
