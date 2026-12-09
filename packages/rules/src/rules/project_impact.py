"""Project result check (brief 124): did the target KPI move after the project, proven from the line's own data.

A project is marked done on ``change_on``. This module compares the KPI over the production days before with the
production days after, using the deterministic definitions in ``rules.kpi`` (OEE, availability, performance, quality),
and labels the change: improved, no change, worse, or not enough data.

Rules, all fixed:

* Windows: up to ``window_days`` calendar days before ``change_on`` and from ``change_on`` to ``as_of`` (at most
  ``window_days``). A production day is a UTC date with production counts.
* Minimum data: ``MIN_PRODUCTION_DAYS`` (10) production days on each side, else "not enough data" and no number.
* Same shift pattern: only shifts that ran on both sides are compared; others are left out of both sides and named
  in the warnings, so adding or dropping a shift is not mistaken for an improvement.
* Planned downtime is excluded: ``rules.kpi`` removes it from planned production time (it is not a loss).
* Noise: the change must exceed ``NOISE_FACTOR`` (2) standard errors of the difference between the daily values of
  the two sides (and at least ``MIN_CHANGE_POINTS``), else "no change". Days that swing widely need a bigger move.
* Confidence (high | medium | low) comes from days of data and how far the change is past the noise band.

Payback is the actual cost against the dollar value of the measured change: points of the KPI x planned production
minutes per production day = productive minutes gained, priced at the downtime cost per hour the caller passes
(the line's setting), over the production days the line actually runs.

No LLM, no randomness, no I/O. These are production KPIs; they never say a part is compatible or safe to install.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict

from .kpi import KPI_SOURCE, Oee, Period, Stop, oee

CALCULATOR_VERSION = "project-impact-1"
IMPACT_SOURCE = (
    "Before/after comparison of the target KPI from the line's MES production counts and stops "
    "(definitions: " + KPI_SOURCE + ") Minimum 10 production days each side, same shifts on both sides, planned "
    "downtime excluded; a change counts when it exceeds two standard errors of the difference between daily values "
    "(the conventional noise band) and 0.5 points.")

MIN_PRODUCTION_DAYS = 10
DEFAULT_WINDOW_DAYS = 28
MIN_WINDOW_DAYS = 7
MAX_WINDOW_DAYS = 90
NOISE_FACTOR = 2.0
MIN_CHANGE_POINTS = 0.5
MAX_SOURCES = 10

KPIS = ("oee", "availability", "performance", "quality")
KPI_LABELS = {"oee": "OEE", "availability": "availability", "performance": "performance", "quality": "quality"}
Label = Literal["improved", "no_change", "worse", "not_enough_data"]
Confidence = Literal["high", "medium", "low", "none"]


class ImpactInputError(ValueError):
    """The caller asked for something the rule cannot compute (unknown KPI, window out of range, bad cost)."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Side(_Frozen):
    start: date
    end: date                          # exclusive
    production_days: int
    value: Optional[float]             # percent
    planned_production_minutes: float
    planned_downtime_minutes: float
    periods: int


class Impact(_Frozen):
    kpi: str
    kpi_label: str
    label: Label
    delta_points: Optional[float]
    threshold_points: Optional[float]
    confidence: Confidence
    reason: Optional[str]              # why there is no number
    before: Side
    after: Side
    shifts: list[str]
    warnings: list[str]
    target_reached: Optional[bool]
    formula: dict[str, str]
    data_sources: list[str]
    source: str
    calculator_version: str = CALCULATOR_VERSION


class Payback(_Frozen):
    status: Literal["ok", "no_gain", "needs_cost", "needs_downtime_cost", "needs_result"]
    message: str
    actual_cost: Optional[float] = None
    downtime_cost_per_hour: Optional[float] = None
    minutes_gained_per_day: Optional[float] = None
    value_per_day: Optional[float] = None
    production_days_per_year: Optional[float] = None
    value_per_year: Optional[float] = None
    payback_months: Optional[float] = None
    formula: str = ""


# ---- helpers ------------------------------------------------------------------------------------

def _shift(p: Period) -> str:
    return p.shift or "-"


def _day(p: Period) -> date:
    return p.start.astimezone(timezone.utc).date()


def _metric(o: Oee, kpi: str) -> Optional[float]:
    v = getattr(o, kpi)
    return None if v is None else v * 100


def _produced(p: Period) -> bool:
    return p.good + p.scrap > 0 and p.end > p.start


def _sd(xs: Sequence[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _round(x: Optional[float], n: int = 3) -> Optional[float]:
    return None if x is None else round(x, n)


def _fmt(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x:.1f}%"


def _side(periods: list[Period], stops: Sequence[Stop], kpi: str, start: date, end: date) -> tuple[Side, list[float]]:
    o = oee(periods, stops, key="window")
    by_day: dict[date, list[Period]] = defaultdict(list)
    for p in periods:
        if _produced(p):
            by_day[_day(p)].append(p)
    daily = []
    for d in sorted(by_day):
        v = _metric(oee(by_day[d], stops, key=d.isoformat()), kpi)
        if v is not None:
            daily.append(v)
    side = Side(start=start, end=end, production_days=len(by_day), value=_round(_metric(o, kpi)),
                planned_production_minutes=o.inputs.planned_production_minutes,
                planned_downtime_minutes=o.inputs.planned_downtime_minutes, periods=len(periods))
    return side, daily


def _empty(start: date, end: date) -> Side:
    return Side(start=start, end=end, production_days=0, value=None, planned_production_minutes=0.0,
                planned_downtime_minutes=0.0, periods=0)


def _sources(periods: Sequence[Period]) -> list[str]:
    names = {p.ref.rsplit(" row ", 1)[0] for p in periods if p.ref}
    return sorted(n for n in names if n)[:MAX_SOURCES]


# ---- the check ----------------------------------------------------------------------------------

def assess(periods: Sequence[Period], stops: Sequence[Stop], *, kpi: str = "oee", change_on: date,
           as_of: datetime, window_days: int = DEFAULT_WINDOW_DAYS, line_id: Optional[str] = None,
           target: Optional[float] = None) -> Impact:
    """Compare ``kpi`` before and after ``change_on``. ``target`` is a percent, for the reached-target flag."""
    if kpi not in KPIS:
        raise ImpactInputError(f"kpi must be one of {list(KPIS)}")
    if not MIN_WINDOW_DAYS <= window_days <= MAX_WINDOW_DAYS:
        raise ImpactInputError(f"window_days must be {MIN_WINDOW_DAYS} to {MAX_WINDOW_DAYS}")
    as_of_day = as_of.astimezone(timezone.utc).date() if as_of.tzinfo else as_of.date()
    if as_of_day < change_on:
        raise ImpactInputError("as_of is before the day the project was marked done")
    b_start, a_end = change_on - timedelta(days=window_days), min(change_on + timedelta(days=window_days),
                                                                  as_of_day + timedelta(days=1))
    mine = [p for p in periods if line_id is None or p.line_id in (None, line_id)]
    my_stops = [s for s in stops if line_id is None or s.line_id in (None, line_id)]
    before_all = [p for p in mine if b_start <= _day(p) < change_on and _produced(p)]
    after_all = [p for p in mine if change_on <= _day(p) < a_end and _produced(p)]

    warnings: list[str] = []
    sb, sa = {_shift(p) for p in before_all}, {_shift(p) for p in after_all}
    common = sorted(sb & sa)
    if before_all and after_all and common:
        for name in sorted(sb - sa):
            warnings.append(f"shift {name} ran before the change but not after: left out of both sides")
        for name in sorted(sa - sb):
            warnings.append(f"shift {name} ran after the change but not before: left out of both sides")
        before = [p for p in before_all if _shift(p) in common]
        after = [p for p in after_all if _shift(p) in common]
    else:
        before, after = before_all, after_all
    before_side, b_daily = _side(before, my_stops, kpi, b_start, change_on) if before else (
        _empty(b_start, change_on), [])
    after_side, a_daily = _side(after, my_stops, kpi, change_on, a_end) if after else (_empty(change_on, a_end), [])

    label_kpi = KPI_LABELS[kpi]
    formula = {"before": f"Before: {label_kpi} {_fmt(before_side.value)} over {before_side.production_days} "
                         f"production days ({b_start.isoformat()} to {change_on.isoformat()})",
               "after": f"After: {label_kpi} {_fmt(after_side.value)} over {after_side.production_days} "
                        f"production days ({change_on.isoformat()} to {a_end.isoformat()})"}
    base = dict(kpi=kpi, kpi_label=label_kpi, before=before_side, after=after_side, shifts=common,
                warnings=warnings, formula=formula, data_sources=_sources(before + after), source=IMPACT_SOURCE)

    short = []
    if before_side.production_days < MIN_PRODUCTION_DAYS:
        short.append(f"{before_side.production_days} production days before the change")
    if after_side.production_days < MIN_PRODUCTION_DAYS:
        short.append(f"{after_side.production_days} production days after the change")
    if before_all and after_all and not common:
        reason = (f"No shift ran both before ({', '.join(sorted(sb))}) and after ({', '.join(sorted(sa))}) the change: "
                  "the shift pattern changed, so the two sides cannot be compared.")
    elif short:
        reason = f"Not enough data: {' and '.join(short)}; need at least {MIN_PRODUCTION_DAYS} on each side."
    else:
        reason = None
    if reason is not None or before_side.value is None or after_side.value is None:
        return Impact(label="not_enough_data", delta_points=None, threshold_points=None, confidence="none",
                      reason=reason or "The KPI cannot be computed from this data.", target_reached=None, **base)

    delta = after_side.value - before_side.value
    se = math.sqrt(_sd(b_daily) ** 2 / max(len(b_daily), 1) + _sd(a_daily) ** 2 / max(len(a_daily), 1))
    threshold = max(MIN_CHANGE_POINTS, NOISE_FACTOR * se)
    label: Label = "improved" if delta >= threshold else "worse" if delta <= -threshold else "no_change"
    days = min(before_side.production_days, after_side.production_days)
    margin = abs(delta) / threshold
    if label == "no_change":
        confidence: Confidence = "high" if days >= 20 and threshold <= 2.0 else "medium"
    elif margin >= 2 and days >= 20:
        confidence = "high"
    elif margin >= 1.5:
        confidence = "medium"
    else:
        confidence = "low"
    reached = None if target is None else after_side.value >= target
    formula["change"] = (f"Change = {_fmt(after_side.value)} - {_fmt(before_side.value)} = {delta:+.1f} points; "
                         f"noise band = max({MIN_CHANGE_POINTS}, {NOISE_FACTOR:g} x {se:.2f}) = {threshold:.2f} points")
    return Impact(label=label, delta_points=round(delta, 3), threshold_points=round(threshold, 3),
                  confidence=confidence, reason=None, target_reached=reached, **base)


def headline(i: Impact) -> str:
    """The one-line result: "improved, +3.1 OEE points" / "no change" / "not enough data (reason)"."""
    if i.label == "not_enough_data":
        return f"not enough data ({i.reason})"
    if i.label == "no_change":
        return f"no change ({i.delta_points:+.1f} {i.kpi_label} points, inside the noise band)"
    return f"{'improved' if i.label == 'improved' else 'worse'}, {i.delta_points:+.1f} {i.kpi_label} points"


def payback(i: Impact, *, actual_cost: Optional[float], downtime_cost_per_hour: Optional[float]) -> Payback:
    """Actual cost against the dollar value of the measured change."""
    for name, v in (("actual_cost", actual_cost), ("downtime_cost_per_hour", downtime_cost_per_hour)):
        if v is not None and (v != v or v < 0 or v == float("inf")):
            raise ImpactInputError(f"{name} must be a finite number, 0 or more")
    if i.label == "not_enough_data":
        return Payback(status="needs_result", message="Payback needs a measured result first: not enough data yet.")
    if actual_cost is None:
        return Payback(status="needs_cost", message="Enter the actual cost to see the payback.",
                       downtime_cost_per_hour=downtime_cost_per_hour)
    if downtime_cost_per_hour is None or downtime_cost_per_hour <= 0:
        return Payback(status="needs_downtime_cost", actual_cost=actual_cost,
                       message="Set the downtime cost per hour on the line's machines to price the change.")
    if i.label != "improved" or i.delta_points is None:
        return Payback(status="no_gain", actual_cost=actual_cost, downtime_cost_per_hour=downtime_cost_per_hour,
                       message="No measured gain, so there is no payback.")
    a = i.after
    per_day_minutes = a.planned_production_minutes / a.production_days
    gained = i.delta_points / 100 * per_day_minutes
    per_day = gained / 60 * downtime_cost_per_hour
    span = max((a.end - a.start).days, 1)
    days_year = a.production_days / span * 365
    per_year = per_day * days_year
    months = actual_cost / per_year * 12 if per_year > 0 else None
    formula = (f"{i.delta_points:+.1f} points x {per_day_minutes:.0f} planned min/day = {gained:.1f} min/day gained; "
               f"x {downtime_cost_per_hour:,.0f}/h = {per_day:,.0f}/day; x {days_year:.0f} production days/year = "
               f"{per_year:,.0f}/year; cost {actual_cost:,.0f} pays back in "
               f"{'n/a' if months is None else f'{months:.1f}'} months")
    return Payback(status="ok", message="Payback from the measured change.", actual_cost=actual_cost,
                   downtime_cost_per_hour=downtime_cost_per_hour, minutes_gained_per_day=round(gained, 2),
                   value_per_day=round(per_day, 2), production_days_per_year=round(days_year, 1),
                   value_per_year=round(per_year, 2), payback_months=None if months is None else round(months, 2),
                   formula=formula)


__all__ = ["CALCULATOR_VERSION", "IMPACT_SOURCE", "Impact", "ImpactInputError", "KPIS", "MIN_PRODUCTION_DAYS",
           "Payback", "Side", "assess", "headline", "payback"]
