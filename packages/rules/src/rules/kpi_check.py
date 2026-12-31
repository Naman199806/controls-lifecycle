"""KPI check (brief 161): the plant's own KPI next to Racklore's, for every period, with the inputs and formulas.

A plant manager asks "how do I know your OEE is right?". This answers it shift by shift: the value the plant's
system reported, the value `rules.kpi.oee` computes from the imported counts and stop log, the difference in
percentage points, and whether it is within TOLERANCE_POINTS. Misses are listed, never hidden.

Coverage warning (fixed rule): for a period, when the stop log's first-to-last stop span covers less than
COVERAGE_MIN_SHARE of planned production time and planned production time is over LONG_PERIOD_FACTOR x a normal
period of that line (the median planned production time of the periods checked), the stop log probably misses
stops for part of the period, so availability reads too high. Seen on a public brick-plant dataset (Zenodo
10.5281/zenodo.17855209): 12 double-shift days whose stops cover only the first shift.

Live against theirs (brief 369), ``compare_shift``: per shift, our number from the live connection beside the
plant's own (their export, or typed in by a named person): good parts, rejects, downtime minutes, stops, availability,
OEE. A difference is split by fixed steps. Our number is re-worked one difference of method at a time, in this order:

    shift_start     ours over their shift window instead of ours
    time_not_read   their stops and count rows inside the time the connection did not read
    planned         the planned / unplanned mark their log (or stated method) gives the same stop
    short_stops     our stops shorter than the length they say they leave out
    ideal_cycle     their ideal cycle time
    only_ours       our unplanned stops their log does not have
    only_theirs     their unplanned stops we do not have

Each step's change is that cause's part. What is left between the last figure and theirs is "not explained", with its
size; it is never spread over the parts, so difference = parts + not explained, always. A verdict exists only against
limits agreed with the plant. A live number is never filled from the export.

Fixed rules only: no LLM, no randomness; the same inputs give the same answer. These are production KPIs; they
never say a part is compatible or safe to install.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from statistics import median
from typing import Iterable, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict

from .kpi import KPI_SOURCE, OeeInputs, Period, Stop, _clip, _length, _subtract, _union, oee

KpiName = Literal["availability", "performance", "quality", "oee"]
KPIS: tuple[KpiName, ...] = ("availability", "performance", "quality", "oee")
TOLERANCE_POINTS = 2.0          # within this many percentage points counts as agreeing
COVERAGE_MIN_SHARE = 0.6        # stop span below this share of planned production time ...
LONG_PERIOD_FACTOR = 1.5        # ... on a period over this many normal periods -> coverage warning
COVERAGE_WARNING = ("stops may be missing for part of this period: the stop log covers less than 60% of planned "
                    "production time on a period over 1.5x a normal shift, so availability may read too high")
CHECK_SOURCE = (f"Racklore values: {KPI_SOURCE} Compared with the plant's own reported values per period; within "
                f"{TOLERANCE_POINTS:g} percentage points counts as agreeing.")


# ---- inputs -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PlantKpis:
    """What the plant's own system reported for a period, 0 to 1 (performance may pass 1). None = not reported."""
    availability: Optional[float] = None
    performance: Optional[float] = None
    quality: Optional[float] = None
    oee: Optional[float] = None

    def get(self, kpi: KpiName) -> Optional[float]:
        return getattr(self, kpi)


@dataclass(frozen=True)
class CheckPeriod:
    period: Period
    label: str
    plant: PlantKpis = field(default_factory=PlantKpis)
    ideal_cycle_basis: Optional[str] = None      # "rated" | "derived" | None (the import did not say)


# ---- outputs ------------------------------------------------------------------------------------------------

class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class KpiCheckRow(_Frozen):
    """One period and one KPI."""
    period_key: str
    label: str
    kpi: KpiName
    plant: Optional[float]
    racklore: Optional[float]
    difference_points: Optional[float]           # (Racklore - plant) x 100
    within_tolerance: Optional[bool]             # None when either side is missing


class PeriodDetail(_Frozen):
    key: str
    label: str
    start: datetime
    end: datetime
    stops_logged: int
    first_stop: Optional[datetime]
    last_stop_end: Optional[datetime]
    coverage_warning: Optional[str]
    ideal_cycle_basis: Optional[str]
    inputs: OeeInputs
    formula: dict[str, str]
    warnings: list[str]
    ref: str


class KpiSummary(_Frozen):
    kpi: KpiName
    compared: int                                # periods with both a plant and a Racklore value
    within: int
    share_within: Optional[float]
    max_abs_difference_points: Optional[float]
    coverage_warnings: int                       # compared periods that carry a coverage warning


class KpiCheck(_Frozen):
    rows: list[KpiCheckRow]
    periods: list[PeriodDetail]
    summary: dict[str, KpiSummary]
    has_plant_values: bool
    normal_period_minutes: Optional[float]
    tolerance_points: float = TOLERANCE_POINTS
    source: str = CHECK_SOURCE


# ---- rules --------------------------------------------------------------------------------------------------

def coverage_warning(*, planned_production_minutes: float, normal_minutes: Optional[float],
                     first_stop: Optional[datetime], last_stop_end: Optional[datetime]) -> Optional[str]:
    """COVERAGE_WARNING when the period is long (over LONG_PERIOD_FACTOR x normal) and its stops span less than
    COVERAGE_MIN_SHARE of planned production time; otherwise None."""
    if not normal_minutes or planned_production_minutes <= LONG_PERIOD_FACTOR * normal_minutes:
        return None
    span = 0.0
    if first_stop is not None and last_stop_end is not None:
        span = max((last_stop_end - first_stop).total_seconds() / 60, 0.0)
    return COVERAGE_WARNING if span < COVERAGE_MIN_SHARE * planned_production_minutes else None


def independence(bases: Iterable[Optional[str]]) -> dict[str, str]:
    """Plain words on what the check proves, for the ideal-cycle bases of the periods checked."""
    b = {x for x in bases if x}
    out = {
        "availability": ("Independent: Racklore's availability comes only from the imported stop log and the "
                         "period length, never from the plant's availability."),
        "quality": "Independent: good / total from the imported counts.",
    }
    if b == {"derived"}:
        out["performance"] = ("Performance is not independent here: the ideal cycle time was derived from the "
                              "plant's own run time (plant run time / plant ideal quantity), so performance and OEE "
                              "mostly re-state the plant's numbers. OEE = good x ideal cycle / planned production "
                              "time, so it checks planned production time and counts; availability is the "
                              "independent check.")
    elif b == {"rated"}:
        out["performance"] = ("Independent: the ideal cycle time is the rated speed from the import, not derived "
                              "from the plant's run time.")
    elif b:
        out["performance"] = ("The ideal cycle basis is mixed in this range: performance is independent only for "
                              "periods with a rated ideal cycle.")
    else:
        out["performance"] = ("The import does not say where the ideal cycle time came from. If it was derived from "
                              "the plant's own run time, performance and OEE are not independent checks.")
    return out


def _round(x: Optional[float], n: int = 6) -> Optional[float]:
    return None if x is None else round(x, n)


def _period_key(p: Period) -> tuple:
    return p._key()


def kpi_check(periods: Sequence[CheckPeriod], stops: Sequence[Stop], *,
              normal_period_minutes: Optional[float] = None) -> KpiCheck:
    """One row per period and KPI (plant vs Racklore), each period's inputs, formulas and coverage warning, and a
    summary per KPI. `normal_period_minutes` defaults to the median planned production time of the periods."""
    ps = sorted(periods, key=lambda c: (_period_key(c.period), c.label))
    ss = sorted(stops, key=Stop._key)
    by_start = sorted(ss, key=lambda s: (s.start, Stop._key(s)))
    starts = [s.start for s in by_start]
    longest = max((s.end - s.start for s in ss), default=None)

    def near(p: Period) -> list[Stop]:
        if longest is None:
            return []
        lo = bisect.bisect_left(starts, p.start - longest)
        hi = bisect.bisect_left(starts, p.end)
        return [s for s in by_start[lo:hi] if s.end > p.start and s.start < p.end]

    computed = []
    for c in ps:
        mine = near(c.period)
        computed.append((c, mine, oee([c.period], mine, key=c.label)))
    ppts = [o.inputs.planned_production_minutes for _, _, o in computed if o.inputs.planned_production_minutes > 0]
    normal = normal_period_minutes if normal_period_minutes is not None else (median(ppts) if ppts else None)

    rows: list[KpiCheckRow] = []
    details: list[PeriodDetail] = []
    for i, (c, mine, o) in enumerate(computed):
        key = f"{c.period.start.isoformat()}|{c.period.line_id or ''}|{c.period.machine_id or ''}|{i}"
        applies = [s for s in mine if _same_scope(s, c.period)]
        first = max(min(s.start for s in applies), c.period.start) if applies else None
        last = min(max(s.end for s in applies), c.period.end) if applies else None
        warn = coverage_warning(planned_production_minutes=o.inputs.planned_production_minutes,
                                normal_minutes=normal, first_stop=first, last_stop_end=last)
        details.append(PeriodDetail(
            key=key, label=c.label, start=c.period.start, end=c.period.end, stops_logged=len(applies),
            first_stop=first, last_stop_end=last, coverage_warning=warn, ideal_cycle_basis=c.ideal_cycle_basis,
            inputs=o.inputs, formula=o.formula, warnings=list(o.warnings), ref=c.period.ref))
        for kpi in KPIS:
            ours = getattr(o, kpi)
            theirs = c.plant.get(kpi)
            diff = None if ours is None or theirs is None else round((ours - theirs) * 100, 6)
            rows.append(KpiCheckRow(period_key=key, label=c.label, kpi=kpi, plant=_round(theirs), racklore=_round(ours),
                                    difference_points=diff,
                                    within_tolerance=None if diff is None else abs(diff) <= TOLERANCE_POINTS))
    warned = {d.key for d in details if d.coverage_warning}
    summary: dict[str, KpiSummary] = {}
    for kpi in KPIS:
        got = [r for r in rows if r.kpi == kpi and r.within_tolerance is not None]
        within = sum(1 for r in got if r.within_tolerance)
        summary[kpi] = KpiSummary(
            kpi=kpi, compared=len(got), within=within, share_within=within / len(got) if got else None,
            max_abs_difference_points=max((abs(r.difference_points or 0) for r in got), default=None),
            coverage_warnings=sum(1 for r in got if r.period_key in warned))
    return KpiCheck(rows=rows, periods=details, summary=summary,
                    has_plant_values=any(c.plant.get(k) is not None for c in ps for k in KPIS),
                    normal_period_minutes=normal)


def _same_scope(s: Stop, p: Period) -> bool:
    """The stops `rules.kpi.oee` applies to this period (same line; for a machine period, its own or line-wide)."""
    if p.line_id is not None and s.line_id is not None and s.line_id != p.line_id:
        return False
    if p.machine_id is not None:
        return s.machine_id is None or s.machine_id == p.machine_id
    return True


# ---- live against theirs (brief 369) -----------------------------------------------------------------------

LIVE_METRICS: tuple[str, ...] = ("good", "rejects", "downtime_minutes", "stops", "availability", "oee")
CAUSES: tuple[str, ...] = ("shift_start", "time_not_read", "planned", "short_stops", "ideal_cycle", "only_ours",
                           "only_theirs")
SAME_STOP = timedelta(seconds=120)          # two records this close are one stop (clocks differ by a little)
MATCHED_MINUTES = 1.0                       # the same stop, lengths this far apart or more, is listed
LARGEST = 5                                 # unexplained stops listed per shift
SHOWN = 0.05                                # a part or a remainder below this is nothing
ShiftStatus = Literal["inside", "outside", "not_compared", "no_limits"]


@dataclass(frozen=True)
class CmpStop:
    start: datetime
    end: datetime
    planned: bool = False
    machine_id: Optional[str] = None
    reason: Optional[str] = None
    ref: str = ""

    def _key(self):
        return (self.start, self.end, self.machine_id or "", self.planned, self.reason or "", self.ref)


@dataclass(frozen=True)
class CountRow:
    start: datetime
    end: datetime
    good: int
    rejects: int


@dataclass(frozen=True)
class OurShift:
    """What the live connection read for one shift. ``present`` False: it read nothing, so there is no number."""
    present: bool
    good: Optional[int]                     # the line's counting machine; None when there is no count
    rejects: Optional[int]
    ideal_cycle_seconds: Optional[float]
    stops: tuple[CmpStop, ...] = ()
    unread: tuple[tuple[datetime, datetime], ...] = ()
    source: str = "live connection"
    # stretches that were not read whose parts `good` and `rejects` already hold, from the counter (brief 383)
    held: tuple[tuple[datetime, datetime], ...] = ()


@dataclass(frozen=True)
class TheirShift:
    """The plant's numbers for one shift. ``values`` by metric (availability and OEE in percent), ``sources`` says
    where each came from. ``stops`` None: they gave no stop log, only totals."""
    values: dict[str, float]
    sources: dict[str, str]
    window: Optional[tuple[datetime, datetime]] = None
    stops: Optional[tuple[CmpStop, ...]] = None
    ideal_cycle_seconds: Optional[float] = None
    rows: tuple[CountRow, ...] = ()


@dataclass(frozen=True)
class TheirMethod:
    """How the plant says it counts. Nothing stated means nothing is assumed."""
    planned_counted_as_downtime: bool = False
    short_stop_minutes: Optional[float] = None


@dataclass(frozen=True)
class ShiftInput:
    key: str
    label: str
    start: datetime
    end: datetime
    ours: OurShift
    theirs: Optional[TheirShift]
    ours_in_their_window: Optional[tuple[int, int]] = None      # our good and rejects counted over their window


class CausePart(_Frozen):
    cause: str
    amount: float                           # what the cause makes our number differ by, in the metric's unit
    minutes: Optional[float] = None         # ideal_cycle: the same, in minutes of ideal running time


class MetricRow(_Frozen):
    metric: str
    theirs: Optional[float]
    theirs_source: Optional[str]
    ours: Optional[float]
    ours_source: Optional[str]
    difference: Optional[float]             # ours - theirs (availability and OEE: percentage points)
    parts: list[CausePart]
    not_explained: Optional[float]
    parts_cancel: bool = False              # the totals agree and what is under them does not
    limit: Optional[float] = None
    inside: Optional[bool] = None


class StopSide(_Frozen):
    start: datetime
    end: datetime
    minutes: float
    reason: Optional[str]


class StopPair(_Frozen):
    ours: Optional[StopSide]
    theirs: Optional[StopSide]
    minutes: float                          # ours - theirs


class ShiftComparison(_Frozen):
    key: str
    label: str
    start: datetime
    end: datetime
    their_start: Optional[datetime]
    their_end: Optional[datetime]
    status: ShiftStatus
    not_compared_reason: Optional[str]      # no_plant_number | no_live_data | limited_number_missing
    unread_minutes: float
    metrics: list[MetricRow]
    unexplained_stops: list[StopPair]


class ShiftSummary(_Frozen):
    shifts: int
    compared: int                           # inside + outside + compared without limits
    inside: int
    outside: int
    not_compared: int
    no_limits: int
    not_compared_reasons: dict[str, int]
    causes: dict[str, dict[str, float]]     # what was not inside: size by metric and cause
    not_explained: dict[str, float]


@dataclass(frozen=True)
class _State:
    """Our number's inputs; each step changes one thing."""
    start: datetime
    end: datetime
    stops: tuple[CmpStop, ...]
    unread: tuple[tuple[datetime, datetime], ...]
    good: Optional[int]
    rejects: Optional[int]
    cycle: Optional[float]


def _ts(t: datetime) -> int:
    return int(t.timestamp())


def _spans(items) -> list[tuple[int, int]]:
    return [(_ts(a), _ts(b)) for a, b in items]


def _in_window(stops: Sequence[CmpStop], start: datetime, end: datetime) -> list[CmpStop]:
    return [x for x in stops if x.end > start and x.start < end]


def _down_seconds(st: _State) -> tuple[int, int]:
    """(unplanned seconds, planned-production seconds) of the window less what was not read; a planned stop wins
    over an unplanned one in the same minutes, as in ``rules.kpi``."""
    lo, hi = _ts(st.start), _ts(st.end)
    read = _subtract([(lo, hi)], _union(_clip(_spans(st.unread), lo, hi)))

    def inside(planned: bool):
        got = _union(_spans((x.start, x.end) for x in st.stops if x.planned is planned))
        return _union(p for a, b in read for p in _clip(got, a, b))

    planned = inside(True)
    return _length(_subtract(inside(False), planned)), _length(read) - _length(planned)


def _measure(st: _State) -> dict[str, Optional[float]]:
    down, ppt = _down_seconds(st)
    lost = _union(_spans(st.unread))
    out: dict[str, Optional[float]] = {
        "good": None if st.good is None else float(st.good),
        "rejects": None if st.rejects is None else float(st.rejects),
        "downtime_minutes": down / 60,
        "stops": float(sum(1 for x in _in_window(st.stops, st.start, st.end)
                           if not x.planned and _length(_subtract([(_ts(x.start), _ts(x.end))], lost)) > 0)),
        "availability": (ppt - down) / ppt * 100 if ppt > 0 else None,
        "oee": None,
    }
    if ppt > 0 and st.good is not None and st.cycle:
        out["oee"] = st.good * st.cycle / ppt * 100
    return out


def _same_stop(a: CmpStop, b: CmpStop) -> bool:
    if a.machine_id and b.machine_id and a.machine_id != b.machine_id:
        return False
    return a.start <= b.end + SAME_STOP and b.start <= a.end + SAME_STOP


def _steps(x: ShiftInput, method: TheirMethod) -> list[tuple[str, _State]]:
    """Our inputs, then our inputs after each difference of method in turn (the module docstring's order)."""
    o, t = x.ours, x.theirs
    cur = _State(start=x.start, end=x.end, stops=tuple(sorted(o.stops, key=CmpStop._key)), unread=o.unread,
                 good=o.good, rejects=o.rejects, cycle=o.ideal_cycle_seconds)
    out = [("", cur)]
    if t is None or not o.present:
        return out

    def step(cause: str, **change) -> None:
        nonlocal cur
        cur = replace(cur, **change)
        out.append((cause, cur))

    if t.window and (abs((t.window[0] - x.start).total_seconds()) >= 60
                     or abs((t.window[1] - x.end).total_seconds()) >= 60):
        counts = x.ours_in_their_window
        step("shift_start", start=t.window[0], end=t.window[1],
             good=cur.good if counts is None or cur.good is None else counts[0],
             rejects=cur.rejects if counts is None or cur.rejects is None else counts[1])
    theirs = None if t.stops is None else tuple(sorted(t.stops, key=CmpStop._key))
    log = theirs or ()
    if cur.unread:
        lost = _union(_spans(cur.unread))

        def unseen(a: datetime, b: datetime) -> bool:
            return not _subtract([(_ts(a), _ts(b))], lost)

        whole = [b for b in _in_window(log, cur.start, cur.end) if unseen(b.start, b.end)]
        pieces = [replace(b, start=max(b.start, u0), end=min(b.end, u1))
                  for b in log if b not in whole for u0, u1 in cur.unread if b.start < u1 and b.end > u0]
        rows = [r for r in t.rows if r.start >= cur.start and r.end <= cur.end and unseen(r.start, r.end)]
        # their counts of a stretch are not added where the counter already gave ours (brief 383)
        counts_to_add = [r for r in rows if not any(r.start < b and r.end > a for a, b in o.held)]
        if whole or pieces or rows:
            step("time_not_read", unread=(), stops=cur.stops + tuple(whole) + tuple(pieces),
                 good=None if cur.good is None else cur.good + sum(r.good for r in counts_to_add),
                 rejects=None if cur.rejects is None else cur.rejects + sum(r.rejects for r in counts_to_add))
    marked: list[CmpStop] = []
    for a in cur.stops:
        match = next((b for b in log if _same_stop(a, b)), None)
        if match is not None:
            marked.append(replace(a, planned=match.planned))
        elif a.planned and method.planned_counted_as_downtime:
            marked.append(replace(a, planned=False))
        else:
            marked.append(a)
    step("planned", stops=tuple(marked))
    if method.short_stop_minutes:
        shortest = timedelta(minutes=method.short_stop_minutes)
        step("short_stops", stops=tuple(a for a in cur.stops if a.planned or a.end - a.start >= shortest
                                        or any(_same_stop(a, b) for b in log)))
    if t.ideal_cycle_seconds and cur.cycle and abs(t.ideal_cycle_seconds - cur.cycle) > 0.005:
        step("ideal_cycle", cycle=t.ideal_cycle_seconds)
    if theirs is not None:
        step("only_ours", stops=tuple(a for a in cur.stops if a.planned or any(_same_stop(a, b) for b in theirs)))
        have = cur.stops
        step("only_theirs", stops=have + tuple(b for b in _in_window(theirs, cur.start, cur.end)
                                               if not b.planned and not any(_same_stop(a, b) for a in have)))
    return out


def _side(s: CmpStop, lo: datetime, hi: datetime) -> StopSide:
    minutes = max((min(s.end, hi) - max(s.start, lo)).total_seconds(), 0) / 60
    return StopSide(start=s.start, end=s.end, minutes=round(minutes, 1), reason=s.reason)


def _unexplained_stops(x: ShiftInput, method: TheirMethod) -> list[StopPair]:
    """Unplanned stops one side has and the other does not, and the same stop with another length: largest first."""
    t = x.theirs
    if t is None or t.stops is None or not x.ours.present:
        return []
    lo, hi = t.window or (x.start, x.end)
    mine = _in_window(sorted(x.ours.stops, key=CmpStop._key), lo, hi)
    log = _in_window(sorted(t.stops, key=CmpStop._key), lo, hi)
    shortest = timedelta(minutes=method.short_stop_minutes or 0)
    pairs: list[StopPair] = []
    used: set[int] = set()
    for a in mine:
        i = next((i for i, b in enumerate(log) if i not in used and _same_stop(a, b)), None)
        if i is not None:
            used.add(i)
            b = log[i]
            if a.planned or b.planned:
                continue                                    # a planned mark that differs is a named part
            ours, theirs = _side(a, lo, hi), _side(b, lo, hi)
            if abs(ours.minutes - theirs.minutes) >= MATCHED_MINUTES:
                pairs.append(StopPair(ours=ours, theirs=theirs, minutes=round(ours.minutes - theirs.minutes, 1)))
        elif not a.planned and not any(_same_stop(a, b) for b in log) and a.end - a.start >= shortest:
            ours = _side(a, lo, hi)
            pairs.append(StopPair(ours=ours, theirs=None, minutes=ours.minutes))
    for i, b in enumerate(log):
        if i in used or b.planned or any(_same_stop(a, b) for a in mine):
            continue
        if any(b.start >= u0 and b.end <= u1 for u0, u1 in x.ours.unread):
            continue                                        # not read: a named part
        theirs = _side(b, lo, hi)
        pairs.append(StopPair(ours=None, theirs=theirs, minutes=-theirs.minutes))
    return sorted(pairs, key=lambda p: (-abs(p.minutes), (p.ours or p.theirs).start))[:LARGEST]


def compare_shift(x: ShiftInput, *, method: TheirMethod = TheirMethod(),
                  limits: Optional[dict[str, float]] = None) -> ShiftComparison:
    """One shift, our live number beside theirs, each difference split into its causes. ``limits``: the largest
    difference agreed for each metric (availability and OEE in points)."""
    limits = {k: v for k, v in (limits or {}).items() if k in LIVE_METRICS and v is not None}
    o, t = x.ours, x.theirs
    steps = _steps(x, method)
    figures = [_measure(st) for _, st in steps]
    rows: list[MetricRow] = []
    for metric in LIVE_METRICS:
        mine = figures[0][metric] if o.present else None
        theirs = None if t is None else t.values.get(metric)
        diff = None if mine is None or theirs is None else mine - theirs
        parts: list[CausePart] = []
        left = None
        if diff is not None:
            for i in range(1, len(steps)):
                before, after = figures[i - 1][metric], figures[i][metric]
                if before is None or after is None or abs(before - after) < SHOWN:
                    continue
                cause, st = steps[i]
                minutes = (round(st.good * (steps[i - 1][1].cycle - st.cycle) / 60, 3)
                           if cause == "ideal_cycle" and metric == "oee" else None)
                parts.append(CausePart(cause=cause, amount=round(before - after, 6), minutes=minutes))
            left = round(diff - sum(p.amount for p in parts), 6)
        cancel = diff is not None and abs(diff) < 0.5 and sum(abs(p.amount) for p in parts) + abs(left or 0) >= 1
        limit = limits.get(metric)
        rows.append(MetricRow(
            metric=metric, theirs=_round(theirs), theirs_source=None if theirs is None else t.sources.get(metric),
            ours=_round(mine), ours_source=None if mine is None else o.source, difference=_round(diff), parts=parts,
            not_explained=left, parts_cancel=cancel, limit=limit,
            inside=None if diff is None or limit is None else abs(diff) <= limit + 1e-9))
    reason = None
    if t is None or not t.values:
        status, reason = "not_compared", "no_plant_number"
    elif not o.present:
        status, reason = "not_compared", "no_live_data"
    elif any(r.inside is False for r in rows):
        status = "outside"
    elif limits and any(r.limit is not None and r.difference is None for r in rows):
        status, reason = "not_compared", "limited_number_missing"
    elif all(r.difference is None for r in rows):
        status, reason = "not_compared", "no_plant_number"
    else:
        status = "inside" if limits else "no_limits"
    return ShiftComparison(
        key=x.key, label=x.label, start=x.start, end=x.end,
        their_start=t.window[0] if t and t.window else None, their_end=t.window[1] if t and t.window else None,
        status=status, not_compared_reason=reason,
        unread_minutes=round(_length(_union(_clip(_spans(o.unread), _ts(x.start), _ts(x.end)))) / 60, 1),
        metrics=rows, unexplained_stops=_unexplained_stops(x, method))


def log_totals(stops: Sequence[CmpStop], start: datetime, end: datetime) -> tuple[float, int]:
    """Downtime minutes and stops of a stop log in [start, end), counted as our side is (``rules.kpi``)."""
    got = _measure(_State(start=start, end=end, stops=tuple(stops), unread=(), good=None, rejects=None, cycle=None))
    return round(got["downtime_minutes"], 3), int(got["stops"])


def summarize_shifts(shifts: Sequence[ShiftComparison]) -> ShiftSummary:
    """Counts by status, and what the rest was: the parts of every number outside its limit (without limits: of every
    compared number)."""
    n = {k: sum(1 for x in shifts if x.status == k) for k in ("inside", "outside", "not_compared", "no_limits")}
    reasons: dict[str, int] = {}
    causes: dict[str, dict[str, float]] = {}
    left: dict[str, float] = {}
    for x in shifts:
        if x.not_compared_reason:
            reasons[x.not_compared_reason] = reasons.get(x.not_compared_reason, 0) + 1
        if x.status not in ("outside", "no_limits"):
            continue
        for m in x.metrics:
            if x.status == "outside" and m.inside is not False:
                continue
            for p in m.parts:
                by = causes.setdefault(m.metric, {})
                by[p.cause] = round(by.get(p.cause, 0.0) + abs(p.amount), 1)
            if m.not_explained is not None and abs(m.not_explained) >= SHOWN:
                left[m.metric] = round(left.get(m.metric, 0.0) + abs(m.not_explained), 1)
    return ShiftSummary(shifts=len(shifts), compared=n["inside"] + n["outside"] + n["no_limits"], inside=n["inside"],
                        outside=n["outside"], not_compared=n["not_compared"], no_limits=n["no_limits"],
                        not_compared_reasons=reasons, causes=causes, not_explained=left)


__all__ = [
    "CAUSES", "CausePart", "CmpStop", "CountRow", "LIVE_METRICS", "MetricRow", "OurShift", "ShiftComparison",
    "ShiftInput", "ShiftSummary", "StopPair", "StopSide", "TheirMethod", "TheirShift", "compare_shift",
    "log_totals", "summarize_shifts",
    "CHECK_SOURCE", "COVERAGE_MIN_SHARE", "COVERAGE_WARNING", "CheckPeriod", "KPIS", "KpiCheck", "KpiCheckRow",
    "KpiSummary", "LONG_PERIOD_FACTOR", "PeriodDetail", "PlantKpis", "TOLERANCE_POINTS", "coverage_warning",
    "independence", "kpi_check",
]
