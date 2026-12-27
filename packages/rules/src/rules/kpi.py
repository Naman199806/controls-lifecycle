"""Deterministic line KPIs: OEE (availability x performance x quality), loss Pareto, MTBF / MTTR.

Definitions (the standard ones; see KPI_SOURCE):

    period time                = length of the production rows (shift start to end)
    planned production time    = period time - planned downtime (changeover, CIP, breaks, planned maintenance)
    run time                   = planned production time - unplanned downtime
    availability               = run time / planned production time
    performance                = ideal cycle time x total count / run time
    quality                    = good count / total count
    OEE                        = availability x performance x quality
                               = good count x ideal cycle time / planned production time

Planned downtime is excluded from availability: a planned stop shortens the time the line was
meant to run, it is not a loss. Stops are clipped to each production period. On a line-level
period, the stops of all its machines count once where they overlap (time union); a planned stop
wins over an unplanned one in the same minutes. A group (shift, day, line, machine) is computed
from the sums of its inputs, so long periods weigh more than short ones (never a mean of ratios).

MTBF = (basis time - planned stop time - unplanned stop time) / failures; MTTR = unplanned stop
time / failures, where a failure is one unplanned stop of that machine.

Stop class (brief 163): besides `planned`, a stop says whether OEE counts it as lost time (`oee_loss`, default
`not planned`). "Planned - Included in OEE" stops (cleaning, changeovers in Evocon and many MES exports) are
planned and an OEE loss. OEE availability counts every OEE loss: planned production time = period time - stops
that are not an OEE loss; run time = planned production time - OEE-loss time. Unplanned downtime, the Pareto,
MTBF / MTTR and impact keep using `planned` as before.

Coverage warning (brief 163): every OEE result carries ``rules.kpi_check.coverage_warning`` when one of its
periods is long and its stop log covers too little of it, so the warning shows wherever OEE shows.

No LLM, no randomness: inputs are sorted before any sum, so the same inputs give the same answer.
These are production KPIs; they never say a part is compatible or safe to install.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from itertools import accumulate
from typing import Iterable, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict

KPI_SOURCE = ("ISO 22400-2:2014 KPIs for manufacturing operations management (availability, effectiveness, "
              "quality ratio, OEE index) and Nakajima, Introduction to TPM (1988). "
              "Planned downtime is excluded from availability.")

GroupBy = Literal["line", "machine", "shift", "day"]
ParetoBy = Literal["reason", "machine", "machine_reason"]
TOP_LOSSES = 5
FLAT_POINTS = 0.05            # |change| below this many OEE points reads as flat


# ---- inputs -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Period:
    """Counts for one production period (usually a shift) of a line, or of one machine."""
    line_id: Optional[str]
    machine_id: Optional[str]
    shift: Optional[str]
    start: datetime
    end: datetime
    good: int
    scrap: int
    ideal_cycle_seconds: float
    ref: str = ""             # provenance, e.g. "mes.csv row 4"

    def _key(self):
        return (self.start, self.end, self.line_id or "", self.machine_id or "", self.shift or "", self.ref)


@dataclass(frozen=True)
class Stop:
    """One stop. machine_id None means the whole line stopped."""
    line_id: Optional[str]
    machine_id: Optional[str]
    start: datetime
    end: datetime
    planned: bool
    reason_code: Optional[str]
    reason_text: Optional[str]
    ref: str = ""
    oee_loss: Optional[bool] = None     # does OEE count it as lost time? None -> not planned (always a bool after)

    def __post_init__(self) -> None:
        if self.oee_loss is None:
            object.__setattr__(self, "oee_loss", not self.planned)

    def _key(self):
        return (self.start, self.end, self.line_id or "", self.machine_id or "", self.planned,
                self.reason_code or "", self.reason_text or "", self.ref, bool(self.oee_loss))


# ---- outputs ------------------------------------------------------------------------------

class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class OeeInputs(_Frozen):
    period_minutes: float
    planned_downtime_minutes: float
    planned_production_minutes: float
    unplanned_downtime_minutes: float
    run_minutes: float
    total_count: int
    good_count: int
    scrap_count: int
    ideal_output_minutes: float      # sum of ideal cycle time x total count
    periods: int
    planned_loss_minutes: float = 0.0    # planned stops OEE counts as lost time ("Planned - Included in OEE")


class Oee(_Frozen):
    key: str
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]
    oee: Optional[float]
    inputs: OeeInputs
    formula: dict[str, str]
    warnings: list[str]
    source: str = KPI_SOURCE


class Change(_Frozen):
    oee_points: Optional[float]
    availability_points: Optional[float]
    performance_points: Optional[float]
    quality_points: Optional[float]
    direction: Literal["up", "down", "flat", "unknown"]


class ParetoRow(_Frozen):
    key: str
    label: str
    machine_id: Optional[str]
    reason_code: Optional[str]
    reason_text: Optional[str]
    minutes: float
    events: int
    share: float
    cumulative_share: float


class Reliability(_Frozen):
    machine_id: str
    failures: int
    downtime_minutes: float
    planned_minutes: float
    basis_minutes: float
    mtbf_minutes: Optional[float]
    mttr_minutes: Optional[float]
    formula: dict[str, str]


class Window(_Frozen):
    start: datetime
    end: datetime

    @property
    def days(self) -> float:
        d = (self.end - self.start).total_seconds() / 86400
        return int(d) if d == int(d) else d


class LineReport(_Frozen):
    line_id: Optional[str]
    window: Window
    previous_window: Window
    current: Oee
    previous: Oee
    change: Change
    trend: list[Oee]               # by day, in the window
    by_shift: list[Oee]
    by_machine: list[Oee]          # only when counts are per machine
    pareto_reason: list[ParetoRow]
    pareto_machine: list[ParetoRow]
    top_losses: list[ParetoRow]    # (machine, reason) pairs, most minutes first
    reliability: list[Reliability]
    planned_downtime_minutes: float
    source: str = KPI_SOURCE


# ---- interval helpers (integer seconds: exact sums) ----------------------------------------

Interval = tuple[int, int]


def _sec(dt: datetime) -> int:
    return int(dt.timestamp())


def _union(intervals: Iterable[Interval]) -> list[Interval]:
    out: list[Interval] = []
    for a, b in sorted(i for i in intervals if i[1] > i[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _length(intervals: Iterable[Interval]) -> int:
    return sum(b - a for a, b in intervals)


def _clip(intervals: Iterable[Interval], lo: int, hi: int) -> list[Interval]:
    return [(max(a, lo), min(b, hi)) for a, b in intervals if min(b, hi) > max(a, lo)]


def _subtract(intervals: list[Interval], cut: list[Interval]) -> list[Interval]:
    out: list[Interval] = []
    for a, b in intervals:
        pieces = [(a, b)]
        for c, d in cut:
            nxt = []
            for x, y in pieces:
                if d <= x or c >= y:
                    nxt.append((x, y))
                    continue
                if c > x:
                    nxt.append((x, c))
                if d < y:
                    nxt.append((d, y))
            pieces = nxt
        out.extend(pieces)
    return out


def _min(seconds: float) -> float:
    m = seconds / 60
    return int(m) if m == int(m) else round(m, 3)


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _applies(stop: Stop, period: Period) -> bool:
    if period.line_id is not None and stop.line_id is not None and stop.line_id != period.line_id:
        return False
    if period.line_id is None and stop.line_id is not None and period.machine_id is None:
        return False
    if period.machine_id is not None:
        return stop.machine_id is None or stop.machine_id == period.machine_id
    return True


# ---- OEE ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class _PeriodScan:
    period_s: int
    excluded_s: int          # planned stops that are not an OEE loss (shorten planned production time)
    unplanned_s: int
    planned_loss_s: int      # planned stops OEE counts as lost time, outside unplanned time
    first_stop: Optional[datetime]
    last_stop_end: Optional[datetime]

    @property
    def ppt_minutes(self) -> float:
        return (self.period_s - self.excluded_s) / 60


def _scan(ps: Sequence[Period], stops: Sequence[Stop]) -> list[Optional[_PeriodScan]]:
    """Stop time of each period by class (None for an empty period). Excluded time (planned, not an OEE loss)
    wins over loss time in the same minutes; overlapping stops count once."""
    ss = sorted(stops, key=Stop._key)
    # Index stops by machine once: a machine period can only be hit by its own stops and machine-less ones.
    # Within those, only the stops that overlap the period in time are looked at (brief 327): the rest clip to
    # nothing. Same result (_union sorts).
    by_machine: dict = {}
    for s in ss:
        by_machine.setdefault(s.machine_id, []).append(s)
    secs = {id(s): (_sec(s.start), _sec(s.end)) for s in ss}     # each stop's seconds once, not once per period
    index: dict = {}     # machine id (None: all stops) -> its stops by start, their starts, the latest end so far

    def overlapping(p: Period) -> list[Stop]:
        got = index.get(p.machine_id)
        if got is None:
            cand = ss if p.machine_id is None else sorted(
                by_machine.get(p.machine_id, []) + by_machine.get(None, []), key=lambda s: s.start)
            got = index[p.machine_id] = (cand, [s.start for s in cand], list(accumulate((s.end for s in cand), max)))
        cand, starts, ends = got
        # before the first index every stop has ended; from the last one on every stop starts too late
        return [s for s in cand[bisect_right(ends, p.start):bisect_left(starts, p.end)]
                if s.end > p.start and _applies(s, p)]

    quiet: dict[int, _PeriodScan] = {}      # most periods have no stop: one record per length is enough
    out: list[Optional[_PeriodScan]] = []
    for p in ps:
        lo, hi = _sec(p.start), _sec(p.end)
        if hi <= lo:
            out.append(None)
            continue
        mine = overlapping(p)
        if not mine:
            out.append(quiet.get(hi - lo) or quiet.setdefault(hi - lo, _PeriodScan(hi - lo, 0, 0, 0, None, None)))
            continue
        excluded = _union(_clip((secs[id(s)] for s in mine if not s.oee_loss), lo, hi))
        loss = _subtract(_union(_clip((secs[id(s)] for s in mine if s.oee_loss), lo, hi)), excluded)
        unplanned = _subtract(_union(_clip((secs[id(s)] for s in mine if s.oee_loss and not s.planned), lo, hi)),
                              excluded)
        out.append(_PeriodScan(
            period_s=hi - lo, excluded_s=_length(excluded), unplanned_s=_length(unplanned),
            planned_loss_s=_length(loss) - _length(unplanned),
            first_stop=max(min(s.start for s in mine), p.start),
            last_stop_end=min(max(s.end for s in mine), p.end)))
    return out


_Scans = dict  # id(period) -> its _PeriodScan (or None): the stops scanned once for every period of a report


def _scan_all(periods: Sequence[Period], stops: Sequence[Stop]) -> "_Scans":
    """One scan of the stop log for all the periods together (brief 167). A period's scan does not depend on the
    other periods, so every OEE, grouping and the coverage warning can reuse it and give the same numbers."""
    ps = list(periods)
    return {id(p): sc for p, sc in zip(ps, _scan(ps, stops))}


def _median_ppt(scans: Sequence[Optional[_PeriodScan]]) -> Optional[float]:
    from statistics import median

    ppts = [sc.ppt_minutes for sc in scans if sc is not None and sc.ppt_minutes > 0]
    return median(ppts) if ppts else None


def oee(periods: Sequence[Period], stops: Sequence[Stop], key: str = "all", *,
        normal_period_minutes: Optional[float] = None, _scans: Optional["_Scans"] = None) -> Oee:
    """OEE of all the given periods together, with the given stops applied to each period.

    `normal_period_minutes` is the normal planned production time of one period of this line, for the coverage
    warning; it defaults to the median over the given periods (pass it when computing one group of many)."""
    from .kpi_check import coverage_warning    # kpi_check imports this module: import here, not at the top

    ps = sorted(periods, key=Period._key)
    period_s = planned_s = unplanned_s = planned_loss_s = 0
    good = scrap = 0
    ideal_s = 0.0
    scans = [_scans[id(p)] for p in ps] if _scans is not None else _scan(ps, stops)
    for p, sc in zip(ps, scans):
        if sc is None:
            continue
        period_s += sc.period_s
        planned_s += sc.excluded_s
        unplanned_s += sc.unplanned_s
        planned_loss_s += sc.planned_loss_s
        good += p.good
        scrap += p.scrap
        ideal_s += p.ideal_cycle_seconds * (p.good + p.scrap)
    total = good + scrap
    ppt_s = period_s - planned_s
    loss_s = unplanned_s + planned_loss_s
    run_s = ppt_s - loss_s
    availability = run_s / ppt_s if ppt_s > 0 else None
    performance = ideal_s / run_s if run_s > 0 else None
    quality = good / total if total > 0 else None
    value = (availability * performance * quality
             if availability is not None and performance is not None and quality is not None else None)
    warnings: list[str] = []
    if not ps:
        warnings.append("no production counts in this period")
    elif ppt_s <= 0:
        warnings.append("no planned production time: the whole period was planned downtime")
    elif run_s <= 0:
        warnings.append("no run time: the line was stopped for the whole planned production time")
    if performance is not None and performance > 1:
        warnings.append("performance is above 100%: the ideal cycle time is probably too slow; check it")
    if ps and total == 0 and run_s > 0:
        warnings.append("no parts counted while the line was running")
    normal = normal_period_minutes if normal_period_minutes is not None else _median_ppt(scans)
    for sc in scans:
        warn = sc and coverage_warning(planned_production_minutes=sc.ppt_minutes, normal_minutes=normal,
                                       first_stop=sc.first_stop, last_stop_end=sc.last_stop_end)
        if warn:
            warnings.append(warn)
            break
    ppt, run, ideal = _min(ppt_s), _min(run_s), round(ideal_s / 60, 3)
    formula = {
        "availability": f"Availability = run time / planned production time = {run} / {ppt} min = {_pct(availability)}",
        "performance": (f"Performance = ideal cycle time x total count / run time = {ideal} / {run} min = "
                        f"{_pct(performance)}"),
        "quality": f"Quality = good / total = {good} / {total} = {_pct(quality)}",
        "oee": (f"OEE = availability x performance x quality = {_pct(availability)} x {_pct(performance)} x "
                f"{_pct(quality)} = {_pct(value)}"),
        "planned_production_time": (f"Planned production time = period time - planned downtime = "
                                    f"{_min(period_s)} - {_min(planned_s)} min = {ppt} min"),
        "run_time": (f"Run time = planned production time - unplanned downtime - planned stops counted in OEE = "
                     f"{ppt} - {_min(unplanned_s)} - {_min(planned_loss_s)} min = {run} min"),
    }
    inputs = OeeInputs(period_minutes=_min(period_s), planned_downtime_minutes=_min(planned_s),
                       planned_production_minutes=ppt, unplanned_downtime_minutes=_min(unplanned_s),
                       run_minutes=run, total_count=total, good_count=good, scrap_count=scrap,
                       ideal_output_minutes=ideal, periods=len(ps), planned_loss_minutes=_min(planned_loss_s))
    return Oee(key=key, availability=availability, performance=performance, quality=quality, oee=value,
               inputs=inputs, formula=formula, warnings=warnings)


def _group_key(p: Period, by: GroupBy) -> Optional[str]:
    if by == "line":
        return p.line_id
    if by == "machine":
        return p.machine_id
    if by == "shift":
        return p.shift or "Unnamed shift"
    return p.start.date().isoformat()


def oee_by(periods: Sequence[Period], stops: Sequence[Stop], by: GroupBy, *,
           normal_period_minutes: Optional[float] = None, _scans: Optional["_Scans"] = None) -> list[Oee]:
    """OEE per line, machine (machine-level counts only), shift label or day (UTC date of the period
    start), sorted by key. The coverage warning compares each period with the normal period of all `periods`."""
    if by not in ("line", "machine", "shift", "day"):
        raise ValueError(f"group by must be line, machine, shift or day, not {by!r}")
    groups: dict[str, list[Period]] = defaultdict(list)
    for p in periods:
        k = _group_key(p, by)
        if k is not None:
            groups[k].append(p)
    if _scans is None:    # one scan for all the groups, not one per group (brief 167)
        _scans = _scan_all(periods, stops)
    normal = (normal_period_minutes if normal_period_minutes is not None
              else _median_ppt([_scans[id(p)] for p in sorted(periods, key=Period._key)]))
    return [oee(groups[k], stops, key=k, normal_period_minutes=normal, _scans=_scans) for k in sorted(groups)]


def normal_minutes(periods: Sequence[Period], stops: Sequence[Stop]) -> Optional[float]:
    """The median planned production time of one period (the coverage warning's normal period), or None."""
    return _median_ppt(_scan(sorted(periods, key=Period._key), stops))


def compare(current: Oee, previous: Oee) -> Change:
    """Change from the previous period, in percentage points (None when either side is unknown)."""
    def pts(a: Optional[float], b: Optional[float]) -> Optional[float]:
        return None if a is None or b is None else (a - b) * 100
    d = pts(current.oee, previous.oee)
    direction = "unknown" if d is None else "up" if d > FLAT_POINTS else "down" if d < -FLAT_POINTS else "flat"
    return Change(oee_points=d, availability_points=pts(current.availability, previous.availability),
                  performance_points=pts(current.performance, previous.performance),
                  quality_points=pts(current.quality, previous.quality), direction=direction)


# ---- losses -------------------------------------------------------------------------------

def _reason_label(code: Optional[str], text: Optional[str]) -> str:
    if code and text and code != text:
        return f"{code} · {text}"
    return code or text or "No reason given"


def pareto(stops: Sequence[Stop], by: ParetoBy, *, start: Optional[datetime] = None,
           end: Optional[datetime] = None) -> list[ParetoRow]:
    """Unplanned stop minutes by reason, machine, or (machine, reason), most minutes first, clipped to
    [start, end) when given. Each stop counts for its own machine (no union across machines here)."""
    lo = _sec(start) if start else None
    hi = _sec(end) if end else None
    acc: dict[str, list] = {}
    for s in sorted(stops, key=Stop._key):
        if s.planned:
            continue
        a, b = _sec(s.start), _sec(s.end)
        if lo is not None:
            a = max(a, lo)
        if hi is not None:
            b = min(b, hi)
        if b <= a:
            continue
        reason_key = s.reason_code or s.reason_text or ""
        if by == "reason":
            key = reason_key
        elif by == "machine":
            key = s.machine_id or ""
        else:
            key = f"{s.machine_id or ''}|{reason_key}"
        row = acc.setdefault(key, [0, 0, s])
        row[0] += b - a
        row[1] += 1
    total = sum(r[0] for r in acc.values())
    out: list[ParetoRow] = []
    running = 0
    for key, (secs, n, first) in sorted(acc.items(), key=lambda kv: (-kv[1][0], kv[0])):
        running += secs
        machine = first.machine_id if by != "reason" else None
        reason = _reason_label(first.reason_code, first.reason_text)
        label = (reason if by == "reason" else (machine or "Line (no machine matched)") if by == "machine"
                 else f"{machine or 'Line (no machine matched)'} · {reason}")
        out.append(ParetoRow(
            key=key or ("none" if by == "reason" else "line"), label=label, machine_id=machine,
            reason_code=first.reason_code if by != "machine" else None,
            reason_text=first.reason_text if by != "machine" else None,
            minutes=_min(secs), events=n, share=secs / total if total else 0.0,
            cumulative_share=running / total if total else 0.0))
    return out


def reliability(stops: Sequence[Stop], *, basis_minutes: float, start: Optional[datetime] = None,
                end: Optional[datetime] = None) -> list[Reliability]:
    """MTBF and MTTR per machine over `basis_minutes` of scheduled time (usually the line's period
    time in the window), most unplanned downtime first. Line-wide stops (no machine) are left out."""
    lo = _sec(start) if start else None
    hi = _sec(end) if end else None
    per: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])   # failures, unplanned s, planned s
    for s in sorted(stops, key=Stop._key):
        if s.machine_id is None:
            continue
        a, b = _sec(s.start), _sec(s.end)
        if lo is not None:
            a = max(a, lo)
        if hi is not None:
            b = min(b, hi)
        if b <= a:
            continue
        row = per[s.machine_id]
        if s.planned:
            row[2] += b - a
        else:
            row[0] += 1
            row[1] += b - a
    out = []
    for mid, (n, down_s, planned_s) in per.items():
        basis_s = basis_minutes * 60
        up_s = max(basis_s - planned_s - down_s, 0)
        mtbf = _min(up_s / n) if n else None
        mttr = _min(down_s / n) if n else None
        out.append(Reliability(
            machine_id=mid, failures=n, downtime_minutes=_min(down_s), planned_minutes=_min(planned_s),
            basis_minutes=basis_minutes, mtbf_minutes=mtbf, mttr_minutes=mttr,
            formula={
                "mtbf": (f"MTBF = (scheduled - planned stops - unplanned stops) / failures = "
                         f"({basis_minutes} - {_min(planned_s)} - {_min(down_s)}) / {n} min"
                         + (f" = {mtbf} min" if mtbf is not None else ": no failures")),
                "mttr": (f"MTTR = unplanned stop time / failures = {_min(down_s)} / {n} min"
                         + (f" = {mttr} min" if mttr is not None else ": no failures")),
            }))
    return sorted(out, key=lambda r: (-r.downtime_minutes, -r.failures, r.machine_id))


# ---- line report --------------------------------------------------------------------------

def _in(p: Period, lo: datetime, hi: datetime) -> bool:
    return lo <= p.start < hi


def line_report(periods: Sequence[Period], stops: Sequence[Stop], *, start: datetime, end: datetime,
                line_id: Optional[str] = None, top: int = TOP_LOSSES,
                downtime_stops: Optional[Sequence[Stop]] = None) -> LineReport:
    """KPIs for [start, end) and the same length just before it: OEE with inputs, daily trend, per shift
    and machine, loss Pareto by reason and machine, top (machine, reason) losses, MTBF / MTTR.
    A production period belongs to the window its start falls in.

    ``downtime_stops`` are the stops the downtime breakdowns (Pareto, MTBF / MTTR) add up, chosen by
    ``rules.downtime`` (brief 357); without them it is ``stops``. OEE always reads ``stops``, the stop log."""
    if end <= start:
        raise ValueError("the window end must be after its start")
    prev_start = start - (end - start)
    cur = [p for p in periods if _in(p, start, end)]
    prev = [p for p in periods if _in(p, prev_start, start)]
    cur_stops = [s for s in stops if s.end > start and s.start < end]
    lost = cur_stops
    if downtime_stops is not None:      # the planned stops stay: MTBF takes their time out of the basis
        lost = [s for s in downtime_stops if s.end > start and s.start < end] + [s for s in cur_stops if s.planned]
    scans = _scan_all(cur + prev, stops)          # once per call, for every period and every grouping below
    normal = _median_ppt([scans[id(p)] for p in sorted(cur + prev, key=Period._key)])
    current = oee(cur, stops, key="current", normal_period_minutes=normal, _scans=scans)
    previous = oee(prev, stops, key="previous", normal_period_minutes=normal, _scans=scans)
    basis = current.inputs.period_minutes or _min((end - start).total_seconds())
    planned_s = _length(_union(_clip(((_sec(s.start), _sec(s.end)) for s in cur_stops if s.planned),
                                     _sec(start), _sec(end))))
    return LineReport(
        line_id=line_id, window=Window(start=start, end=end), previous_window=Window(start=prev_start, end=start),
        current=current, previous=previous, change=compare(current, previous),
        trend=oee_by(cur, stops, "day", normal_period_minutes=normal, _scans=scans),
        by_shift=oee_by(cur, stops, "shift", normal_period_minutes=normal, _scans=scans),
        by_machine=oee_by(cur, stops, "machine", normal_period_minutes=normal, _scans=scans),
        pareto_reason=pareto(lost, "reason", start=start, end=end),
        pareto_machine=pareto(lost, "machine", start=start, end=end),
        top_losses=pareto(lost, "machine_reason", start=start, end=end)[:top],
        reliability=reliability(lost, basis_minutes=basis, start=start, end=end),
        planned_downtime_minutes=_min(planned_s),
    )


__all__ = [
    "Change", "KPI_SOURCE", "LineReport", "Oee", "OeeInputs", "ParetoRow", "Period", "Reliability", "Stop",
    "Window", "compare", "line_report", "normal_minutes", "oee", "oee_by", "pareto", "reliability",
]
