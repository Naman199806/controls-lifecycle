"""KPI check (brief 161): the plant's own KPI next to Racklore's, for every period, with the inputs and formulas.

A plant manager asks "how do I know your OEE is right?". This answers it shift by shift: the value the plant's
system reported, the value `rules.kpi.oee` computes from the imported counts and stop log, the difference in
percentage points, and whether it is within TOLERANCE_POINTS. Misses are listed, never hidden.

Coverage warning (fixed rule): for a period, when the stop log's first-to-last stop span covers less than
COVERAGE_MIN_SHARE of planned production time and planned production time is over LONG_PERIOD_FACTOR x a normal
period of that line (the median planned production time of the periods checked), the stop log probably misses
stops for part of the period, so availability reads too high. Seen on a public brick-plant dataset (Zenodo
10.5281/zenodo.17855209): 12 double-shift days whose stops cover only the first shift.

Fixed rules only: no LLM, no randomness; the same inputs give the same answer. These are production KPIs; they
never say a part is compatible or safe to install.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from typing import Iterable, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict

from .kpi import KPI_SOURCE, OeeInputs, Period, Stop, oee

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


__all__ = [
    "CHECK_SOURCE", "COVERAGE_MIN_SHARE", "COVERAGE_WARNING", "CheckPeriod", "KPIS", "KpiCheck", "KpiCheckRow",
    "KpiSummary", "LONG_PERIOD_FACTOR", "PeriodDetail", "PlantKpis", "TOLERANCE_POINTS", "coverage_warning",
    "independence", "kpi_check",
]
