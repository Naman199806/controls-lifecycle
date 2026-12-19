"""Plant and company roll-up (brief 219): the pure maths. No database, no model.

* Totals are the formula over the summed parts (brief 273): availability = sum of run / sum of planned production time,
  performance = sum of ideal / sum of run, quality = sum good / sum total, OEE = their product. Never an average of
  percentages. A line that gives only ratios (no parts) is weighted by planned production time.
* A line is left out of totals when its week is "not yet trusted" (brief 212's rule, plus brief 214's "check this").
* In the company view a whole plant is left out when any of its lines with data is not trusted.
* "Where to help": OEE at least 3 points under its earlier level in BOTH of the last two weeks, reason coverage under
  80 %, or more than ``OVERDUE_MAX`` overdue tickets.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence

from rules.kpi_library import rollup as _parts_rollup
from store.loss_tree_rules import BIG_LOSSES

OEE_FALL_POINTS = 3.0
COVERAGE_MIN_PCT = 80.0
OVERDUE_MAX = 2                                        # more than this many overdue tickets asks for help
KPIS = ("availability", "performance", "quality", "oee")
LOSS_LABEL = {**{k: label for k, label, _ in BIG_LOSSES}, "unclassified": "Not classified"}
NOT_A_LOSS = ("planned_stop",)


@dataclass(frozen=True)
class LineFacts:
    line_id: str
    line_name: str
    plant_id: str
    plant_name: str
    week: str
    availability: Optional[float]                      # ratios 0..1
    performance: Optional[float]
    quality: Optional[float]
    oee: Optional[float]
    ppt_minutes: float                                 # planned production minutes of the week: the weight
    weeks: tuple[tuple[Optional[float], float], ...]   # (OEE, planned minutes) of 5 weeks, oldest first, this week last
    downtime_minutes: float
    with_reason_minutes: float
    coverage_pct: Optional[float]                      # None: no downtime, nothing to cover
    recovered_minutes: float                           # verified fixes (212)
    trust_reasons: tuple[str, ...]
    has_data: bool
    sample: bool
    open_tickets: int
    overdue_tickets: int
    projects_at_risk: int
    losses: Mapping[str, float] = field(default_factory=dict)            # big loss key -> stop minutes
    reasons_minutes: Mapping[str, float] = field(default_factory=dict)   # reason label -> unplanned minutes
    parts: Mapping[str, float] = field(default_factory=dict)             # the week's OEE inputs (rules.kpi_library names)
    week_parts: tuple[Mapping[str, float], ...] = ()                     # the same for each of ``weeks``


def line_status(f: LineFacts) -> str:
    if not f.has_data:
        return "no_data"
    return "not_yet_trusted" if f.trust_reasons else "trusted"


def _weighted(pairs: Sequence[tuple[Optional[float], float]]) -> Optional[float]:
    got = [(v, w) for v, w in pairs if v is not None and w > 0]
    total = sum(w for _, w in got)
    return None if total <= 0 else round(sum(v * w for v, w in got) / total, 6)


_LIB = {"availability": "availability", "performance": "performance", "quality": "quality_rate", "oee": "oee"}


def _over_parts(parts: Sequence[Mapping[str, float]], key: str) -> Optional[float]:
    got = _parts_rollup(_LIB[key], [p for p in parts if p])
    return None if got is None else round(got / 100, 6)


def _kpi_total(lines: Sequence[LineFacts], key: str) -> Optional[float]:
    if lines and all(f.parts for f in lines if f.has_data and getattr(f, key) is not None):
        return _over_parts([f.parts for f in lines], key)
    return _weighted([(getattr(f, key), f.ppt_minutes) for f in lines])


def _trend_at(lines: Sequence[LineFacts], i: int) -> Optional[float]:
    if lines and all(len(f.week_parts) == len(f.weeks) for f in lines):
        return _over_parts([f.week_parts[i] for f in lines], "oee")
    return _weighted([f.weeks[i] for f in lines])


def _sum(lines: Sequence[LineFacts]) -> dict[str, Any]:
    """Totals over exactly these lines."""
    down = sum(f.downtime_minutes for f in lines if f.coverage_pct is not None)
    with_reason = sum(f.with_reason_minutes for f in lines if f.coverage_pct is not None)
    n = max((len(f.weeks) for f in lines), default=5)
    return {
        **{k: _kpi_total(lines, k) for k in KPIS},
        "trend": [_trend_at(lines, i) for i in range(max(0, n - 4), n)],
        "planned_minutes": round(sum(f.ppt_minutes for f in lines), 1),
        "downtime_minutes": round(sum(f.downtime_minutes for f in lines), 1),
        "recovered_minutes": round(sum(f.recovered_minutes for f in lines), 1),
        "coverage_pct": None if down <= 0 else round(100 * with_reason / down, 1),
        "open_tickets": sum(f.open_tickets for f in lines),
        "overdue_tickets": sum(f.overdue_tickets for f in lines),
        "projects_at_risk": sum(f.projects_at_risk for f in lines),
        "lines_counted": len(lines),
    }


def totals(lines: Sequence[LineFacts]) -> dict[str, Any]:
    """Totals of the trusted lines, with what was left out and why."""
    out = _sum([f for f in lines if line_status(f) == "trusted"])
    out["excluded"] = [{"line_id": f.line_id, "name": f.line_name, "plant_name": f.plant_name,
                        "reasons": list(f.trust_reasons)} for f in lines if line_status(f) == "not_yet_trusted"]
    out["no_data"] = [f.line_name for f in lines if line_status(f) == "no_data"]
    return out


def plant_trust(lines: Sequence[LineFacts]) -> tuple[bool, list[str]]:
    with_data = [f for f in lines if f.has_data]
    if not with_data:
        return False, ["No data for the week on any line"]
    reasons = [f"{f.line_name}: {why}" for f in with_data for why in f.trust_reasons]
    return not reasons, reasons


def help_flags(f: LineFacts) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    values = [v for v, _ in f.weeks]
    if len(values) >= 3:
        earlier = [v for v in values[:-2] if v is not None]
        last_two = values[-2:]
        if earlier and all(v is not None for v in last_two):
            base = sum(earlier) / len(earlier)
            # rounding first: 0.70 - 0.67 is a 3 point fall, not 2.999999
            if all(round((base - v) * 100, 6) >= OEE_FALL_POINTS for v in last_two):
                out.append({"kind": "oee_fall", "reason": (
                    f"OEE fell 3 points or more for 2 weeks: {last_two[0] * 100:.1f}% and {last_two[1] * 100:.1f}% "
                    f"against {base * 100:.1f}% in the weeks before")})
    if f.coverage_pct is not None and f.coverage_pct < COVERAGE_MIN_PCT:
        out.append({"kind": "coverage", "reason":
                    f"Only {f.coverage_pct:.1f}% of stop minutes have a reason (needs {COVERAGE_MIN_PCT:.0f}%)"})
    if f.overdue_tickets > OVERDUE_MAX:
        out.append({"kind": "overdue", "reason": f"{f.overdue_tickets} overdue tickets (more than {OVERDUE_MAX})"})
    return out


def where_to_help(lines: Sequence[LineFacts]) -> list[dict[str, Any]]:
    out = [{"line_id": f.line_id, "line_name": f.line_name, "plant_id": f.plant_id, "plant_name": f.plant_name,
            "trusted": line_status(f) == "trusted", "flags": flags}
           for f in lines if (flags := help_flags(f))]
    return sorted(out, key=lambda x: (-len(x["flags"]), x["plant_name"], x["line_name"]))


def _ranked(lines: Sequence[LineFacts], pick: str) -> list[tuple[str, float, list[dict[str, Any]]]]:
    by_key: dict[str, list[dict[str, Any]]] = {}
    for f in lines:
        for key, minutes in getattr(f, pick).items():
            if minutes > 0 and key not in NOT_A_LOSS:
                by_key.setdefault(key, []).append({"line_id": f.line_id, "line_name": f.line_name,
                                                   "plant_name": f.plant_name, "minutes": round(minutes, 1)})
    out = [(k, round(sum(x["minutes"] for x in v), 1), sorted(v, key=lambda x: (-x["minutes"], x["line_name"])))
           for k, v in by_key.items()]
    return sorted(out, key=lambda x: (-x[1], x[0]))


def biggest_losses(lines: Sequence[LineFacts], *, top: int = 8) -> dict[str, Any]:
    """Six big losses (213) by minutes, and the top recorded reasons, each with the lines they come from."""
    big = [{"key": k, "label": LOSS_LABEL.get(k, k), "minutes": m, "lines": ls} for k, m, ls in _ranked(lines, "losses")]
    reasons = [{"label": k, "minutes": m, "lines": ls} for k, m, ls in _ranked(lines, "reasons_minutes")[:top]]
    return {"big_losses": big, "reasons": reasons, "total_minutes": round(sum(x["minutes"] for x in big), 1)}


def company(lines: Sequence[LineFacts]) -> dict[str, Any]:
    """Per plant, then totals over the trusted plants only."""
    plants: dict[str, list[LineFacts]] = {}
    for f in lines:
        plants.setdefault(f.plant_id, []).append(f)
    rows, counted = [], []
    for plant_id, mine in plants.items():
        ok, reasons = plant_trust(mine)
        rows.append({"plant_id": plant_id, "plant_name": mine[0].plant_name, "trusted": ok, "trust_reasons": reasons,
                     "lines": len(mine), "totals": _sum([f for f in mine if f.has_data])})
        if ok:
            counted += mine
    rows.sort(key=lambda p: p["plant_name"])
    return {"plants": rows, "totals": totals(counted), "losses": biggest_losses([f for f in counted if f.has_data]),
            "help": where_to_help(lines),
            "excluded_plants": [{"plant_id": p["plant_id"], "plant_name": p["plant_name"], "reasons": p["trust_reasons"]}
                                for p in rows if not p["trusted"]]}


def visible_plants(plant_ids: Sequence[str], *, is_admin: bool, is_operations: bool, role: Optional[str],
                   team_plants: set[str]) -> list[str]:
    """Admins and operations see every plant; a plant manager sees the plants of their teams; nobody else."""
    if is_admin or is_operations:
        return list(plant_ids)
    return [p for p in plant_ids if p in team_plants] if role == "manager" else []


def company_allowed(*, is_admin: bool, is_operations: bool) -> bool:
    return is_admin or is_operations
