"""Goal rules (brief 225): fixed, deterministic status projection and cascade arithmetic. No model, no I/O.

Status: a straight-line (least squares) trend through the latest KPI values is read at the due date.
``share = (projected - baseline) / (target - baseline)``; 1.0 or more is on track, ``AT_RISK_SHARE`` or more is at risk,
less is off track. Once the due date has passed, the latest value either met the target or did not. No values: the
result says ``has_data=False`` and is never guessed (it is at risk while there is time left, off track after).

Cascade: amounts that add across owners (minutes, money, counts) must sum to the parent's target. Rates and ratios
(OEE, scrap %, MTTR, Cpk) cannot be summed without weights, so each child must only move the KPI the right way; children
whose target is weaker than the parent's are listed, not hidden.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Optional, Sequence

AT_RISK_SHARE = 0.7
TREND_POINTS = 8
MILESTONE_ON_TRACK_SLACK = 0.1
MILESTONE_AT_RISK_SLACK = 0.25

#: KPI keys whose values add up across plants, departments, teams and people.
ADDITIVE_KEYS = frozenset({
    "downtime_minutes", "cost_of_downtime", "verified_minutes_recovered", "verified_savings", "cost_of_poor_quality",
    "backlog", "stops",
})


@dataclass(frozen=True)
class Status:
    status: str                      # on_track | at_risk | off_track
    projected: Optional[float]
    has_data: bool


@dataclass(frozen=True)
class Cascade:
    rule: str                        # sum | support
    ok: bool
    total: Optional[float] = None    # sum of same-KPI children (sum rule only)
    gap: float = 0.0                 # how far the sum falls short of the parent's target
    supporting: list[str] = field(default_factory=list)    # other KPIs or milestones: contribute, not summed
    below_parent: list[str] = field(default_factory=list)  # rate children with a weaker target than the parent
    wrong_way: list[str] = field(default_factory=list)     # rate children that do not improve on their baseline
    message: str = ""


def direction_of(baseline: float, target: float) -> str:
    return "down" if target < baseline else "up"


def meets(value: float, target: float, direction: str) -> bool:
    return value <= target if direction == "down" else value >= target


def trend_at(points: Sequence[tuple[date, float]], on: date) -> Optional[float]:
    """Least-squares line through the last ``TREND_POINTS`` points, read at ``on``. One point is a flat line."""
    pts = sorted((d, float(v)) for d, v in points if v is not None)[-TREND_POINTS:]
    if not pts:
        return None
    xs = [(d - pts[0][0]).days for d, _ in pts]
    ys = [v for _, v in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    var = sum((x - mx) ** 2 for x in xs)
    if var == 0:
        return my
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var
    return my + slope * ((on - pts[0][0]).days - mx)


def project_status(baseline: float, target: float, due: date, today: date,
                   points: Sequence[tuple[date, float]], direction: Optional[str] = None) -> Status:
    baseline, target = float(baseline), float(target)
    direction = direction or direction_of(baseline, target)
    have = sorted((d, float(v)) for d, v in points if v is not None)
    if not have:
        return Status("off_track" if today > due else "at_risk", None, False)
    if today > due:
        latest = have[-1][1]
        return Status("on_track" if meets(latest, target, direction) else "off_track", latest, True)
    projected = trend_at(have, due)
    assert projected is not None
    projected = round(projected, 4)
    if meets(projected, target, direction):
        return Status("on_track", projected, True)
    gap = target - baseline
    share = (projected - baseline) / gap if gap else 0.0
    return Status("at_risk" if share >= AT_RISK_SHARE else "off_track", projected, True)


def milestone_status(done_share: float, start: date, due: date, today: date) -> Status:
    """A milestone goal: the share of the project's milestones done against the share of time used."""
    if done_share >= 1:
        return Status("on_track", done_share, True)
    if today > due:
        return Status("off_track", done_share, True)
    span = max((due - start).days, 1)
    expected = min(max((today - start).days / span, 0.0), 1.0)
    if done_share >= expected - MILESTONE_ON_TRACK_SLACK:
        return Status("on_track", done_share, True)
    return Status("at_risk" if done_share >= expected - MILESTONE_AT_RISK_SLACK else "off_track", done_share, True)


def is_additive(kpi_key: Optional[str], unit: str = "") -> bool:
    return kpi_key in ADDITIVE_KEYS


def cascade_check(parent: Any, children: Sequence[Any]) -> Cascade:
    """``parent`` and each child need ``id, kpi_key, target, baseline, direction`` (and optionally ``unit``)."""
    same = [c for c in children if parent.kpi_key and c.kpi_key == parent.kpi_key]
    other = [str(c.id) for c in children if not (parent.kpi_key and c.kpi_key == parent.kpi_key)]
    target = float(parent.target)
    if is_additive(parent.kpi_key, getattr(parent, "unit", "")):
        total = round(sum(float(c.target) for c in same), 4)
        over = total - target if parent.direction == "down" else target - total
        gap = round(max(over, 0.0), 4) if same else 0.0
        if not same:
            msg = "No child goal on this KPI yet."
        elif gap:
            msg = f"Children add up to {total:g}; {gap:g} short of the {target:g} target."
        else:
            msg = f"Children add up to {total:g}, which covers the {target:g} target."
        return Cascade("sum", bool(same) and not gap, total=total, gap=gap, supporting=other, message=msg)
    wrong = [str(c.id) for c in same if not _improves(c, parent.direction)]
    below = [str(c.id) for c in same if not meets(float(c.target), target, parent.direction)]
    if not children:
        msg = "No child goal yet."
    elif wrong:
        msg = f"{len(wrong)} child goal(s) do not improve on where they start."
    elif below:
        msg = f"All improve; {len(below)} aim below the {target:g} target, so others must do better."
    else:
        msg = "All child goals support the target."
    return Cascade("support", bool(children) and not wrong, supporting=other, below_parent=below, wrong_way=wrong,
                   message=msg)


def _improves(c: Any, direction: str) -> bool:
    if float(c.baseline) == float(c.target):
        return True
    return direction_of(float(c.baseline), float(c.target)) == direction


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def checkin_period(day: date, cadence: str) -> date:
    return day.replace(day=1) if cadence == "monthly" else week_start(day)


def period_bounds(kind: str, day: date) -> tuple[str, date, date]:
    """(name, first day, last day) of the quarter or year that holds ``day``."""
    if kind == "yearly":
        return str(day.year), date(day.year, 1, 1), date(day.year, 12, 31)
    q = (day.month - 1) // 3
    start = date(day.year, q * 3 + 1, 1)
    nxt = date(day.year + (q == 3), (q * 3 + 3) % 12 + 1, 1)
    return f"{day.year}-Q{q + 1}", start, nxt - timedelta(days=1)


__all__ = ["ADDITIVE_KEYS", "AT_RISK_SHARE", "Cascade", "Status", "cascade_check", "checkin_period", "direction_of",
           "is_additive", "meets", "milestone_status", "period_bounds", "project_status", "trend_at", "week_start"]
