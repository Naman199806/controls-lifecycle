"""One formula per KPI over its inputs ("parts"). A roll-up adds the parts and applies the formula again, so a long
period or a big line weighs more (time or count weighted); percentages are never averaged.

A formula returns None when an input is missing or its denominator is zero: no number rather than a guess."""
from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Mapping, Sequence
from typing import Literal, Optional

from .. import spc

Parts = Mapping[str, float]
Formula = Callable[[Parts], Optional[float]]


def _ratio(num: str, den: str, scale: float = 100.0) -> Formula:
    def f(p: Parts) -> Optional[float]:
        if num not in p or not p.get(den):
            return None
        return p[num] / p[den] * scale
    return f


def _one(name: str) -> Formula:
    return lambda p: p.get(name)


def _oee(p: Parts) -> Optional[float]:
    a, b, c = (FORMULAS[k](p) for k in ("availability", "performance", "quality_rate"))
    return None if a is None or b is None or c is None else a * b * c / 10_000


FORMULAS: dict[str, Formula] = {
    "oee": _oee,
    "availability": _ratio("run_minutes", "planned_production_minutes"),
    "performance": _ratio("ideal_minutes", "run_minutes"),
    "quality_rate": _ratio("good_count", "total_count"),
    "schedule_attainment": _ratio("good_count", "scheduled_count"),
    "units_per_labour_hour": _ratio("good_count", "labour_hours", 1),
    "mtbf": _ratio("up_minutes", "failures", 1 / 60),
    "mttr": _ratio("repair_minutes", "failures", 1),
    "pm_compliance": _ratio("pm_on_time", "pm_due"),
    "planned_work_pct": _ratio("planned_hours", "total_hours"),
    "backlog_weeks": _ratio("backlog_hours", "weekly_crew_hours", 1),
    "repeat_faults": _one("repeat_groups"),
    "first_pass_yield": _ratio("first_pass_good", "units_started"),
    "scrap_pct": _ratio("scrap_count", "total_count"),
    "defect_ppm": _ratio("scrap_count", "total_count", 1_000_000),
    "open_holds": _one("open_count"),
    "customer_complaints": _one("complaint_count"),
    "cost_of_poor_quality": _one("failure_cost"),
    "data_trust": _ratio("trusted", "rated"),
    "plc_changes_reviewed": _ratio("reviewed", "changes"),
    "alarms_per_operator_hour": _ratio("alarms", "operator_hours", 1),
    "cpk": _one("cpk"),
    "ppk": _one("ppk"),
    "cycle_time_vs_standard": _ratio("run_minutes", "ideal_minutes"),
    "open_eng_changes": _one("open_count"),
    "verified_minutes": _one("minutes"),
    "verified_savings": _one("savings"),
    "projects_on_time": _ratio("on_time", "closed_with_due"),
    "gates_on_time": _ratio("on_time", "gates_due"),
    "weeks_to_rate": _ratio("weeks", "launches", 1),
    "ppap_status": _one("open_count"),
    "cost_of_downtime": _one("downtime_cost"),
    "goals_on_track": _ratio("goals_on_track", "goals"),
}

#: A count of what is open: over time the latest one stands; across owners they add.
SNAPSHOTS = frozenset({"repeat_faults", "open_holds", "open_eng_changes", "ppap_status"})
#: The weakest parameter stands, over time and across owners.
WEAKEST = frozenset({"cpk", "ppk"})


def evaluate(key: str, parts: Parts) -> Optional[float]:
    """The KPI's value, or None when it can't be stated (a near-zero divisor makes inf or nan: no number is better than a wrong one)."""
    v = FORMULAS[key](parts)
    return v if v is None or math.isfinite(v) else None


def rollup(key: str, parts: Sequence[Parts], over: Literal["time", "owners"] = "owners") -> Optional[float]:
    """One value of several periods (``over="time"``, oldest first) or several owners."""
    have = [p for p in parts if p]
    if not have:
        return None
    if key in WEAKEST:
        got = [v for p in have if (v := evaluate(key, p)) is not None]
        return min(got) if got else None
    if key in SNAPSHOTS and over == "time":
        return evaluate(key, have[-1])
    total: dict[str, float] = {}
    for p in have:
        for k, v in p.items():
            total[k] = total.get(k, 0.0) + v
    return evaluate(key, total)


def formula_line(key: str, parts: Parts) -> str:
    """The inputs behind a value, for the page: "scrap count 25, total count 1000 = 2.5"."""
    v = evaluate(key, parts)
    if v is None:
        return ""
    return ", ".join(f"{k.replace('_', ' ')} {n:g}" for k, n in parts.items()) + f" = {v:.4g}"


def parameter_capability(values: Sequence[float], *, lsl: Optional[float], usl: Optional[float]
                         ) -> Optional[spc.Capability]:
    """Cpk / Ppk of one process parameter (``rules.spc``). None without spec limits or enough samples."""
    xs = [float(v) for v in values if math.isfinite(v)]
    if len(xs) < spc.MIN_BASELINE or (lsl is None and usl is None):
        return None
    mean = statistics.fmean(xs)
    cap = spc.capability(mean=mean, sigma_within=spc.individuals_limits(xs).sigma, mean_overall=mean,
                         sigma_overall=statistics.stdev(xs), spec=spc.Spec(lsl=lsl, usl=usl))
    return None if cap.cpk is None else cap
