"""KPI values per owner, per day and per week, from rows the store has read (duck typed, so the store and the rules
stay apart). Pure: no I/O, no clock, no LLM. Every number comes from the fixed formulas in ``formulas`` and the
existing rules (``rules.kpi``, ``repeat_faults``, ``spc``).

A week is computed from the week's own inputs, not from its daily results, so weighting is by time and count.
Periods are plant-local days and Monday weeks (brief 273): the zone of the line's shift calendar, the same one the weekly
review and the roll-up use. An owner over several lines uses the zone most of its lines are in."""
from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from .. import data_quality, kpi, repeat_faults
from .catalog import DEFS, DEPARTMENTS
from .formulas import evaluate, parameter_capability

REPEAT_WINDOW_DAYS = 28
NS = uuid.UUID("9d3c6d0e-2240-4d55-9a41-5e1f0a224224")

#: goals(department_key, plant_id) -> statuses of that department's goals (brief 225).
Goals = Callable[[str, Optional[str]], Sequence[str]]
#: work_counts(department_key, plant_id, since) -> {ticket kind: open count, or {"open": n}} (brief 227).
WorkCounts = Callable[[str, Optional[str], date], Mapping[str, Any]]


@dataclass
class Data:
    plants: Sequence[Any] = ()           # id, name
    lines: Sequence[Any] = ()            # id, name, plant_id
    machines: Sequence[Any] = ()         # id, name, line_id, cost_per_hour
    runs: Sequence[Any] = ()             # store.kpis.StoredRun
    stops: Sequence[Any] = ()            # store.kpis.StoredEvent
    tickets: Sequence[Any] = ()          # kind, labels, line_id, machine_id, due_on, created_at, closed_on
    work_orders: Sequence[Any] = ()      # id, machine_id, machine, opened_at, description, failure_code
    plc_changes: Sequence[Any] = ()      # machine_id, created_at, reviewed
    parameters: Sequence[Any] = ()       # machine_id, lsl, usl, samples [(ts, value)]
    projects: Sequence[Any] = ()         # id, kind, line_id, machine_ids, status, due_date, completed_on, result
    milestones: Sequence[Any] = ()       # project_kind, line_id, due_date, done_on
    trust: Sequence[Any] = ()            # line_id, day (local), trusted, rated, kpis
    line_tz: Mapping[str, str] = field(default_factory=dict)   # line id -> IANA zone of its shift calendar; none = UTC


@dataclass(frozen=True)
class TrustDay:
    line_id: str
    day: date
    trusted: int
    rated: int
    kpis: int


@dataclass(frozen=True)
class Value:
    kpi_key: str
    owner_kind: str
    owner_id: str
    plant_id: Optional[str]
    grain: str
    period_start: date
    value: Optional[float]
    status: str                          # live | partial | no_data
    coverage_pct: float
    feed_hint: str
    parts: Mapping[str, float] = field(default_factory=dict)
    department_key: Optional[str] = None


@dataclass(frozen=True)
class Scope:
    kind: str
    id: str
    plant_id: Optional[str]
    line_ids: frozenset[str]
    machine_id: Optional[str] = None
    department_key: Optional[str] = None
    name: str = ""


def zone(tz: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(tz or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone name falls back to UTC, never fails a number
        return ZoneInfo("UTC")


def local_midnight(d: date, tz: Optional[str]) -> datetime:
    """The UTC instant plant-local midnight starts ``d``."""
    return datetime.combine(d, time.min, tzinfo=zone(tz)).astimezone(timezone.utc)


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    current: bool
    tz: str = "UTC"

    @property
    def first_day(self) -> date:
        return self.start.astimezone(zone(self.tz)).date()

    @property
    def end_day(self) -> date:
        return self.end.astimezone(zone(self.tz)).date()

    def on(self, d: Optional[date]) -> bool:
        return d is not None and self.first_day <= d < self.end_day

    def at(self, t: Optional[datetime]) -> bool:
        return t is not None and self.start <= t < self.end

    def day_of(self, t: datetime) -> date:
        return t.astimezone(zone(self.tz)).date()

    def days(self) -> list["Window"]:
        """One window per plant-local day (a day with a clock change is 23 or 25 hours long)."""
        out, d = [], self.first_day
        while d < self.end_day:
            out.append(Window(local_midnight(d, self.tz), local_midnight(d + timedelta(days=1), self.tz), False, self.tz))
            d += timedelta(days=1)
        return out


def department_owner_id(tenant_id: Any, key: str, plant_id: Any) -> str:
    """A stable owner id for a department of one plant (or the company), independent of the org chart's ids."""
    return str(uuid.uuid5(NS, f"{tenant_id}:{key}:{plant_id or 'company'}"))


def _s(x: Any) -> Optional[str]:
    return None if x is None else str(x)


def scopes(data: Data, tenant_id: Any) -> list[Scope]:
    lines = {str(ln.id): ln for ln in data.lines}
    out = [Scope("line", i, str(ln.plant_id), frozenset({i}), name=ln.name) for i, ln in lines.items()]
    for m in data.machines:
        ln = lines.get(str(m.line_id))
        if ln is not None:
            out.append(Scope("machine", str(m.id), str(ln.plant_id), frozenset({str(ln.id)}), str(m.id), name=m.name))
    places: list[tuple[Optional[str], str]] = [(str(p.id), p.name) for p in data.plants]
    places.append((None, "Company"))
    for pid, pname in places:
        ids = frozenset(i for i, ln in lines.items() if pid is None or str(ln.plant_id) == pid)
        for key, label in DEPARTMENTS.items():
            out.append(Scope("department", department_owner_id(tenant_id, key, pid), pid, ids,
                             department_key=key, name=f"{label}, {pname}"))
    return out


class _Index:
    """The data of one owner, picked out once."""

    def __init__(self, data: Data, scope: Scope):
        m = scope.machine_id
        line_of = {str(x.id): str(x.line_id) for x in data.machines}

        def mine(line_id: Any, machine_id: Any, plant_id: Any = None) -> bool:
            if m is not None:
                return _s(machine_id) == m
            ln = _s(line_id) or line_of.get(_s(machine_id) or "")
            if ln is None:                                   # not on a line: its plant's (or the company's) departments
                return scope.kind == "department" and scope.plant_id in (None, _s(plant_id))
            return ln in scope.line_ids

        self.machines = {str(x.id): x for x in data.machines
                         if (str(x.id) == m if m is not None else str(x.line_id) in scope.line_ids)}
        self.runs = [r for r in data.runs if mine(r.line_id, r.machine_id)]
        # operating time of a machine without its own counts is its line's
        self.line_runs = [r for r in data.runs if r.machine_id is None and _s(r.line_id) in scope.line_ids]
        # a stop of the whole line also stops each of its machines
        self.stops = [s for s in data.stops if mine(s.line_id, s.machine_id)
                      or (m is not None and s.machine_id is None and _s(s.line_id) in scope.line_ids)]
        self.tickets = [t for t in data.tickets if mine(t.line_id, t.machine_id, getattr(t, "plant_id", None))]
        self.work_orders = [w for w in data.work_orders if mine(None, w.machine_id)]
        self.plc = [c for c in data.plc_changes if mine(None, c.machine_id)]
        self.params = [p for p in data.parameters if mine(None, p.machine_id)]
        self.projects = [p for p in data.projects
                         if (m in {str(x) for x in p.machine_ids} if m is not None else _s(p.line_id) in scope.line_ids)]
        self.milestones = [x for x in data.milestones if m is None and _s(x.line_id) in scope.line_ids]
        self.trust = [t for t in data.trust if m is None and _s(t.line_id) in scope.line_ids]
        self.line_cost: dict[str, float] = {}
        for x in data.machines:
            if x.cost_per_hour and x.cost_per_hour > 0:
                ln = str(x.line_id)
                self.line_cost[ln] = max(self.line_cost.get(ln, 0.0), float(x.cost_per_hour))


def _period(r: Any) -> kpi.Period:
    return kpi.Period(_s(r.line_id), _s(r.machine_id), r.shift, r.started_at, r.ended_at, r.good, r.scrap,
                      r.ideal_cycle_seconds)


def _stop(s: Any) -> kpi.Stop:
    return kpi.Stop(_s(s.line_id), _s(s.machine_id), s.started_at, s.ended_at, s.planned, s.reason_code,
                    s.reason_text, oee_loss=s.oee_loss)


def _overlap(s: Any, w: Window) -> bool:
    return s.ended_at > w.start and s.started_at < w.end


def production_parts(ix: _Index, w: Window) -> dict[str, float]:
    """The sums OEE is made of, from ``rules.kpi`` (one definition of planned, run and ideal time)."""
    runs = [_period(r) for r in ix.runs if w.at(r.started_at)]
    if not runs:
        return {}
    got = kpi.oee(runs, [_stop(s) for s in ix.stops if _overlap(s, w)]).inputs
    return {"planned_production_minutes": got.planned_production_minutes, "run_minutes": got.run_minutes,
            "ideal_minutes": got.ideal_output_minutes, "good_count": got.good_count,
            "scrap_count": got.scrap_count, "total_count": got.total_count}


def _data_days(ix: _Index, w: Window, runs: Optional[Sequence[Any]] = None) -> tuple[set, set]:
    """(line-days with counts, line-days with anything logged)."""
    counted = {(str(r.line_id), w.day_of(r.started_at)) for r in (ix.runs if runs is None else runs)
               if w.at(r.started_at)}
    active = counted | {(str(s.line_id), w.day_of(s.started_at)) for s in ix.stops if w.at(s.started_at)}
    return counted, active


def _pct(part: float, whole: float) -> float:
    return round(part / whole * 100, 1) if whole else 100.0


def _failures(ix: _Index, w: Window) -> dict[str, float]:
    """MTTR / MTBF inputs from ``rules.kpi.reliability``, summed over the owner's machines."""
    runs = [r for r in ix.runs if w.at(r.started_at)]
    stops = [_stop(s) for s in ix.stops if s.machine_id is not None and _overlap(s, w)]
    failures = repair = up = 0.0
    timed = True
    for mid, m in ix.machines.items():
        own = [r for r in runs if _s(r.machine_id) == mid] or [
            r for r in ix.line_runs if w.at(r.started_at) and _s(r.line_id) == str(m.line_id)]
        basis = sum((r.ended_at - r.started_at).total_seconds() for r in own) / 60
        got = kpi.reliability([s for s in stops if s.machine_id == mid], basis_minutes=basis, start=w.start,
                              end=w.end)
        if got:
            failures += got[0].failures
            repair += got[0].downtime_minutes
        if basis:
            up += max(basis - (got[0].downtime_minutes + got[0].planned_minutes if got else 0.0), 0.0)
        elif got and got[0].failures:
            timed = False                   # a failure with no known operating time: no MTBF
    out = {"failures": failures, "repair_minutes": repair}
    if timed and up:
        out["up_minutes"] = up
    return out


def _cost_of_downtime(ix: _Index, w: Window) -> tuple[dict[str, float], float]:
    """Minutes a line was unplanned-down (overlaps once) x that line's cost per hour (the highest machine setting:
    a stop of one machine stops a serial line)."""
    if not (any(w.at(s.started_at) for s in ix.stops) or any(w.at(r.started_at) for r in ix.runs)):
        return {}, 0.0
    per: dict[str, list[tuple[datetime, datetime]]] = {}
    for s in ix.stops:
        if not s.planned and s.line_id is not None and _overlap(s, w):
            per.setdefault(str(s.line_id), []).append((max(s.started_at, w.start), min(s.ended_at, w.end)))
    minutes = priced = cost = 0.0
    for line_id, spans in per.items():
        total, last = 0.0, None
        for a, b in sorted(spans):
            a = a if last is None else max(a, last)
            if b > a:
                total += (b - a).total_seconds() / 60
                last = b
        minutes += total
        if rate := ix.line_cost.get(line_id):
            priced += total
            cost += total / 60 * rate
    if not ix.line_cost or (minutes and not priced):
        return {}, 0.0
    return {"downtime_cost": round(cost, 2)}, _pct(priced, minutes)


def _projects(key: str, ix: _Index, w: Window) -> tuple[dict[str, float], float]:
    closed = [p for p in ix.projects if p.status == "done" and w.on(p.completed_on)]
    if not closed:
        return {}, 0.0
    if key == "projects_on_time":
        due = [p for p in closed if p.due_date is not None]
        if not due:
            return {}, 0.0
        return ({"on_time": sum(p.completed_on <= p.due_date for p in due), "closed_with_due": len(due)},
                _pct(len(due), len(closed)))
    checked = [p for p in closed if (p.result or {}).get("label") in ("improved", "no_change", "worse")]
    if not checked:
        return {}, 0.0
    minutes = savings = 0.0
    priced = improved = 0
    for p in checked:
        r = p.result
        if r["label"] != "improved":
            continue
        got = (r.get("delta_points") or 0) / 100 * ((r.get("after") or {}).get("planned_production_minutes") or 0)
        improved += 1
        minutes += got
        named = {str(x) for x in p.machine_ids}
        rates = [float(m.cost_per_hour) for i, m in ix.machines.items()
                 if m.cost_per_hour and (i in named if named else str(m.line_id) == str(p.line_id))]
        if rates:
            priced += 1
            savings += got / 60 * max(rates)
    if key == "verified_minutes":
        return {"minutes": round(minutes, 1)}, _pct(len(checked), len(closed))
    if improved and not priced:
        return {}, 0.0
    return {"savings": round(savings, 2)}, min(_pct(len(checked), len(closed)), _pct(priced, improved))


def _measure(key: str, ix: _Index, scope: Scope, w: Window, today: date, goals: Optional[Goals],
             work_counts: Optional[WorkCounts]) -> tuple[dict[str, float], float, str]:
    """(inputs, coverage %, why there is nothing). Empty inputs mean no data."""
    if key in ("oee", "availability", "performance", "quality_rate", "scrap_pct", "defect_ppm",
               "cycle_time_vs_standard"):
        counted, active = _data_days(ix, w)
        return production_parts(ix, w), _pct(len(counted), len(active)), ""
    if key in ("mttr", "mtbf"):
        parts = _failures(ix, w)
        if not parts["failures"]:
            return {}, 0.0, "No machine failures in this period."
        counted, active = _data_days(ix, w, [*ix.runs, *ix.line_runs])
        return parts, _pct(len(counted & active), len(active)) if key == "mtbf" and active else 100.0, ""
    if key == "pm_compliance":
        pms = [t for t in ix.tickets if "PM" in t.labels]
        due = [t for t in pms if w.on(t.due_on) and t.due_on <= today]
        if not due:
            return {}, 0.0, "No PM fell due in this period."
        undated = [t for t in pms if t.due_on is None and w.at(t.created_at)]
        return ({"pm_on_time": sum(t.closed_on is not None and t.closed_on <= t.due_on for t in due),
                 "pm_due": len(due)}, _pct(len(due), len(due) + len(undated)), "")
    if key == "repeat_faults":
        since = w.end - timedelta(days=REPEAT_WINDOW_DAYS)
        orders = [o for o in ix.work_orders if o.opened_at is not None and since <= o.opened_at < w.end]
        if not orders:
            return {}, 0.0, "No work orders in the last 28 days."
        described = sum(bool(o.failure_code or o.description) for o in orders)
        return {"repeat_groups": len(repeat_faults.repeat_groups(orders))}, _pct(described, len(orders)), ""
    if key == "open_holds":
        holds = [t for t in ix.tickets if t.kind == "quality_hold" and t.created_at < w.end]
        if not holds:
            return {}, 0.0, "No quality hold has been recorded."
        return {"open_count": sum(t.closed_on is None or t.closed_on >= w.end_day for t in holds)}, 100.0, ""
    if key == "data_trust":
        days = [t for t in ix.trust if w.on(t.day) and t.rated]
        if not days:
            return {}, 0.0, ""
        return ({"trusted": sum(t.trusted for t in days), "rated": sum(t.rated for t in days)},
                _pct(sum(t.rated for t in days), sum(t.kpis for t in days)), "")
    if key == "plc_changes_reviewed":
        got = [c for c in ix.plc if w.at(c.created_at)]
        if not got:
            return {}, 0.0, "No PLC change in this period."
        return {"reviewed": sum(c.reviewed for c in got), "changes": len(got)}, 100.0, ""
    if key in ("cpk", "ppk"):
        caps = [c for p in ix.params if (c := parameter_capability(
            [v for t, v in p.samples if w.at(t)], lsl=p.lsl, usl=p.usl)) is not None]
        values = [v for c in caps if (v := c.cpk if key == "cpk" else c.ppk) is not None]
        if not values:
            return {}, 0.0, "No parameter has spec limits and at least 10 samples in this period."
        return {key: round(min(values), 3)}, _pct(len(values), len(ix.params)), ""
    if key in ("verified_minutes", "verified_savings", "projects_on_time"):
        parts, cov = _projects(key, ix, w)
        return parts, cov, "" if parts else "No finished project to count in this period."
    if key == "gates_on_time":
        due = [g for g in ix.milestones if g.project_kind == "npi" and w.on(g.due_date)
               and (g.due_date < today or g.done_on is not None)]
        if not due:
            return {}, 0.0, "No launch gate fell due in this period."
        return ({"on_time": sum(g.done_on is not None and g.done_on <= g.due_date for g in due),
                 "gates_due": len(due)}, 100.0, "")
    if key == "cost_of_downtime":
        parts, cov = _cost_of_downtime(ix, w)
        return parts, cov, ""
    if key in ("open_eng_changes", "ppap_status"):
        if work_counts is None or not w.current:
            return {}, 0.0, ""
        counts = work_counts(scope.department_key or "", scope.plant_id, w.first_day)
        n = counts.get("eng_change" if key == "open_eng_changes" else "ppap_item")
        n = n.get("open") if isinstance(n, Mapping) else n
        return ({"open_count": float(n)}, 100.0, "") if n is not None else ({}, 0.0, "")
    if key == "goals_on_track":
        if goals is None or not w.current:
            return {}, 0.0, ""
        agreed = [g for g in goals(scope.department_key or "", scope.plant_id) if g != "proposed"]
        if not agreed:
            return {}, 0.0, "No agreed goals yet."
        return {"goals_on_track": sum(g == "on_track" for g in agreed), "goals": len(agreed)}, 100.0, ""
    return {}, 0.0, ""             # no module feeds it yet


def trust_rows(inputs: Sequence[Any], *, now: datetime) -> list[Any]:
    """Data-trust inputs per line and day from ``rules.data_quality``. ``inputs``: line_id, day, start, end, inputs."""
    out = []
    for x in inputs:
        got = data_quality.assess_inputs(x.inputs, start=x.start, end=x.end, now=min(now, x.end)).kpis.values()
        out.append(TrustDay(x.line_id, x.day, sum(t.status == "trusted" for t in got),
                            sum(t.status != "not_enough_data" for t in got), len(got)))
    return out


def windows(now: datetime, days: int, weeks: int, tz: str = "UTC") -> list[tuple[str, date, Window]]:
    """The last ``days`` plant-local days and ``weeks`` Monday weeks, ending with the one that holds ``now``."""
    today = now.astimezone(zone(tz)).date()

    def at(d: date) -> datetime:
        return local_midnight(d, tz)

    out = [("day", d, Window(at(d), at(d + timedelta(days=1)), d == today, tz))
           for d in (today - timedelta(days=i) for i in range(days - 1, -1, -1))]
    monday = today - timedelta(days=today.weekday())
    out += [("week", d, Window(at(d), at(d + timedelta(days=7)), d == monday, tz))
            for d in (monday - timedelta(weeks=i) for i in range(weeks - 1, -1, -1))]
    return out


def scope_tz(scope: Scope, line_tz: Mapping[str, str]) -> str:
    """The zone an owner's periods are read in: its lines' zone, or the one most of them are in (ties: by name)."""
    seen: dict[str, int] = {}
    for ln in scope.line_ids:
        seen[line_tz.get(ln) or "UTC"] = seen.get(line_tz.get(ln) or "UTC", 0) + 1
    return min(seen, key=lambda z: (-seen[z], z)) if seen else "UTC"


def compute_all(data: Data, *, tenant_id: Any, now: datetime, days: int = 14, weeks: int = 8,
                goals: Optional[Goals] = None, work_counts: Optional[WorkCounts] = None,
                custom: Sequence[Any] = ()) -> list[Value]:
    """Every KPI (and custom KPI) of every owner, per day and per week."""
    from .custom import base_measures, custom_value

    spans_by_zone: dict[str, list[tuple[str, date, Window]]] = {}
    out: list[Value] = []
    for scope in scopes(data, tenant_id):
        tz = scope_tz(scope, data.line_tz)
        spans = spans_by_zone.setdefault(tz, windows(now, days, weeks, tz))
        today = now.astimezone(zone(tz)).date()
        ix = _Index(data, scope)
        dept = scope.department_key
        defs = [d for d in DEFS if scope.kind in d.owner_kinds and dept in (None, d.department_key)]
        mine = [c for c in custom if c.owner_kind == scope.kind and dept in (None, c.department_key)]
        for grain, start, w in spans:
            def put(key: str, value: Optional[float], cov: float, hint: str, parts: Mapping[str, float]) -> None:
                status = "no_data" if value is None else "partial" if cov < 99.95 else "live"
                out.append(Value(key, scope.kind, scope.id, scope.plant_id, grain, start,
                                 None if value is None else round(value, 4), status,
                                 0.0 if value is None else cov, "" if status == "live" else hint, parts,
                                 scope.department_key))

            for d in defs:
                parts, cov, why = _measure(d.key, ix, scope, w, today, goals, work_counts)
                put(d.key, evaluate(d.key, parts), cov, f"{why} {d.feed_hint}".strip(), parts)
            if mine:
                per_day = base_measures(ix, w)
                counted, active = _data_days(ix, w)
                for c in mine:
                    put(c.key, custom_value(c, per_day), _pct(len(counted), len(active)),
                        "Fed by Line data: production counts and the stop log.",
                        {m: sum(p.get(m, 0) for p in per_day) for m in c.measures})
    return out
