"""Custom KPIs: an admin builds one from existing measures with a sum, ratio, average or per-unit rule. It is marked
as custom and needs a written definition. Same fixed arithmetic as the library; no free-form expressions."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional

from .catalog import DEPARTMENTS

MEASURES: dict[str, str] = {
    "good_count": "Good units", "scrap_count": "Scrapped units", "total_count": "Total units",
    "run_minutes": "Run time (min)", "planned_production_minutes": "Planned production time (min)",
    "ideal_minutes": "Ideal time for the output (min)", "unplanned_stop_minutes": "Unplanned stop time (min)",
    "stop_count": "Unplanned stops",
}
#: op -> (label, measures needed: lowest, highest)
OPS: dict[str, tuple[str, int, int]] = {
    "sum": ("Sum", 1, 6), "ratio": ("Ratio (first / second)", 2, 2),
    "average": ("Average per day with data", 1, 1), "per_unit": ("Per good unit", 1, 1),
}
OWNER_KINDS = ("line", "machine", "department")


class KpiSpecError(ValueError):
    def __init__(self, message: str, *, field: str):
        super().__init__(message)
        self.message, self.field = message, field


@dataclass(frozen=True)
class CustomSpec:
    key: str
    name: str
    definition: str
    department_key: str
    unit: str
    direction: str
    owner_kind: str
    op: str
    measures: tuple[str, ...]

    @property
    def formula_text(self) -> str:
        names = [MEASURES[m] for m in self.measures]
        if self.op == "average":
            return f"{names[0]}, average per day with data"
        if self.op == "per_unit":
            return f"{names[0]} / good units"
        return (" + " if self.op == "sum" else " / ").join(names)


def validate_custom(c: CustomSpec) -> None:
    if not c.name.strip():
        raise KpiSpecError("Give the KPI a name.", field="name")
    if len(c.definition.strip()) < 10:
        raise KpiSpecError("Write what this KPI means (at least 10 characters).", field="definition")
    if c.department_key not in DEPARTMENTS:
        raise KpiSpecError("Pick one of the 8 departments.", field="department_key")
    if c.direction not in ("up", "down"):
        raise KpiSpecError("Say whether up or down is good.", field="direction")
    if c.owner_kind not in OWNER_KINDS:
        raise KpiSpecError("A custom KPI is per line, machine or department.", field="owner_kind")
    if c.op not in OPS:
        raise KpiSpecError("Pick sum, ratio, average or per unit.", field="op")
    label, lo, hi = OPS[c.op]
    if not lo <= len(c.measures) <= hi:
        raise KpiSpecError(f"{label} needs {lo if lo == hi else f'{lo} to {hi}'} measure(s).", field="measures")
    unknown = [m for m in c.measures if m not in MEASURES]
    if unknown:
        raise KpiSpecError(f"Unknown measure: {', '.join(unknown)}.", field="measures")


def base_measures(ix: Any, w: Any) -> list[dict[str, float]]:
    """The measures of one owner for each day of the window (empty dict: a day without data)."""
    from .compute import Window, production_parts

    out = []
    day = w.start
    while day < w.end:
        d = Window(day, day + timedelta(days=1), False)
        parts = production_parts(ix, d)
        if parts or any(d.at(s.started_at) for s in ix.stops):
            stops = [s for s in ix.stops if not s.planned and d.at(s.started_at)]
            parts = {**parts, "stop_count": len(stops), "unplanned_stop_minutes": round(
                sum((s.ended_at - s.started_at).total_seconds() for s in stops) / 60, 3)}
        out.append(parts)
        day = d.end
    return out


def custom_value(c: CustomSpec, days: Sequence[Mapping[str, float]]) -> Optional[float]:
    """Computed from the period's totals, never from a mean of daily ratios."""
    def total(m: str) -> Optional[float]:
        got = [d[m] for d in days if m in d]
        return sum(got) if got else None

    sums = [total(m) for m in c.measures]
    if not sums or any(v is None for v in sums):
        return None
    if c.op == "sum":
        return sum(sums)  # type: ignore[arg-type]
    if c.op == "average":
        return sums[0] / sum(c.measures[0] in d for d in days)  # type: ignore[operator]
    den = sums[1] if c.op == "ratio" else total("good_count")
    return sums[0] / den if den else None  # type: ignore[operator]


@dataclass(frozen=True)
class PreviewOwner:
    owner_id: str
    name: str
    value: Optional[float]
    days_with_data: int
    formula: str


@dataclass(frozen=True)
class Preview:
    month_start: date
    month_end: date                      # exclusive
    formula_text: str
    owners: list[PreviewOwner]


def last_month(now: datetime) -> tuple[date, date]:
    end = now.astimezone(timezone.utc).date().replace(day=1)
    return (end - timedelta(days=1)).replace(day=1), end


def preview_custom(c: CustomSpec, data: Any, *, now: datetime, tenant_id: Any = "preview") -> Preview:
    """The formula against last calendar month's data, per owner (owners with data first, at most 20)."""
    from .compute import Window, _Index, scopes

    validate_custom(c)
    first, end = last_month(now)
    w = Window(datetime.combine(first, time.min, tzinfo=timezone.utc),
               datetime.combine(end, time.min, tzinfo=timezone.utc), False)
    out = []
    for scope in scopes(data, tenant_id):
        if scope.kind != c.owner_kind or (scope.kind == "department" and scope.department_key != c.department_key):
            continue
        days = base_measures(_Index(data, scope), w)
        value = custom_value(c, days)
        inputs = ", ".join(f"{MEASURES[m]} {sum(d.get(m, 0) for d in days):.12g}" for m in c.measures)
        out.append(PreviewOwner(scope.id, scope.name, None if value is None else round(value, 4),
                                sum(bool(d) for d in days),
                                f"{inputs} -> {value:.4g}" if value is not None else "No data last month."))
    out.sort(key=lambda o: (o.value is None, o.name))
    return Preview(first, end, c.formula_text, out[:20])
