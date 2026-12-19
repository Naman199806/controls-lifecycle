"""KPI values per owner (brief 224): read the rows the KPI library computes from, save its results, read them back.

The formulas are in ``rules.kpi_library``; this module only reads and writes (RLS: the caller's tenant). Other briefs'
stores (org 223, goals 225, department work 227) are used when they exist and left out when they do not, so their
KPIs say "no data yet". Restricted tickets are never counted. Read-only toward plant systems.
"""
from __future__ import annotations

import importlib
import inspect
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text

from . import data_quality, kpis, permissions, process_params
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

MAX_ROWS = 20_000
MAX_PARAMETERS = 500
MAX_CUSTOM = 50
TRUST_DAYS = 14


@dataclass(frozen=True)
class KpiValue:
    """The contract type (docs/org-contract.md), plus the grain, the inputs and where a department sits."""
    kpi_key: str
    owner_kind: str
    owner_id: str
    period_start: date
    value: Optional[float]
    status: str                          # live | partial | no_data
    coverage_pct: float
    feed_hint: str
    grain: str = "week"
    plant_id: Optional[str] = None
    department_key: Optional[str] = None
    owner_name: str = ""
    parts: dict[str, float] = field(default_factory=dict)


# ---- other briefs' stores ------------------------------------------------------------------

def _module(name: str) -> Any:
    try:
        return importlib.import_module(f"store.{name}")
    except ImportError:
        return None


def _call(fn: Callable[..., Any], s: TenantSession, *args: Any) -> Any:
    """The contract names functions without a session; a repository may still take one first."""
    params = list(inspect.signature(fn).parameters)
    return fn(s, *args) if params and params[0] in ("s", "session") else fn(*args)


def goal_statuses(s: TenantSession) -> Optional[Callable[[str, Optional[str]], list[str]]]:
    """(department, plant) -> statuses of the goals held by that department's people (223 + 225), or None."""
    org, goals = _module("org"), _module("goals")
    if org is None or goals is None:
        return None
    members = [r.user_id for r in rows(s, "select user_id from tenant_member where tenant_id = :t limit 2000",
                                       t=s.tenant_id)]
    placed = [(u, d) for u in members if (d := _call(org.department_of, s, u)) is not None]
    if hasattr(goals, "goals_for"):
        goals_for: Callable[[Any], Any] = lambda user_id: _call(goals.goals_for, s, user_id)
    else:                                       # the real module: ``goals_for`` lives on the Goals class, over its repo
        everyone = goals.SqlRepo(s).goals()
        goals_for = lambda user_id: [g for g in everyone if str(g.person_id) == str(user_id)]

    def statuses(key: str, plant_id: Optional[str]) -> list[str]:
        got = {}
        for user_id, dept in placed:
            if dept.key == key and (plant_id is None or dept.plant_id is None or str(dept.plant_id) == plant_id):
                got.update({g.id: g.status for g in goals_for(user_id)})
        return list(got.values())

    return statuses


def work_counts(s: TenantSession) -> Optional[Callable[[str, Optional[str], date], Any]]:
    mod = _module("department_work")
    if mod is None:
        return None
    return lambda key, plant_id, since: _call(mod.work_counts, s, key, plant_id, since)


# ---- read what the formulas need ------------------------------------------------------------

def _ns(rs: Sequence[Any]) -> list[SimpleNamespace]:
    return [SimpleNamespace(**r._mapping) for r in rs]


def _midnight(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _zone(tz: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(tz or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone name reads as UTC
        return ZoneInfo("UTC")


def _local_midnight(d: date, tz: Optional[str]) -> datetime:
    return datetime.combine(d, time.min, tzinfo=_zone(tz)).astimezone(timezone.utc)


def line_zones(s: TenantSession) -> dict[str, str]:
    """Line id -> the IANA zone of its shift calendar. A line without a calendar is read in UTC."""
    return {str(r.line_id): r.tz for r in rows(s, "select line_id, tz from line_shift_calendar limit :n", n=MAX_ROWS)}


def load_data(s: TenantSession, *, now: datetime, weeks: int = 8) -> dict[str, Any]:
    """The keyword arguments of ``rules.kpi_library.Data`` (and ``trust_inputs``), bounded.

    Periods are plant-local (brief 273), so the rows are read from a day before the first local week to a day after the
    last: a zone is up to 14 hours from UTC."""
    today = now.astimezone(timezone.utc).date()
    first = today - timedelta(days=today.weekday() + 1, weeks=weeks - 1)
    start, end = _midnight(first - timedelta(days=28)), _midnight(today + timedelta(days=8))
    zones = line_zones(s)
    n = MAX_ROWS
    out: dict[str, Any] = {
        "plants": _ns(rows(s, "select id, name from plant order by name limit :n", n=n)),
        "lines": _ns(rows(s, "select id, name, plant_id from line order by name limit :n", n=n)),
        "machines": _ns(rows(s, "select id, name, line_id, downtime_cost_per_hour as cost_per_hour from machine "
                                "order by name limit :n", n=n)),
        "runs": kpis.runs_between(s, start, end),
        "stops": kpis.events_between(s, start, end),
        "tickets": _ns(rows(s, "select t.kind, t.labels, t.plant_id, t.line_id, t.machine_id, t.due_on, "
                               "t.created_at, case when t.status in ('done', 'verified') then coalesce("
                               "(select max(e.at) from ticket_event e where e.ticket_id = t.id and e.kind = 'status' "
                               "and e.text like '%Done'), t.updated_at)::date end as closed_on from ticket t "
                               "where not t.restricted order by t.created_at desc limit :n", n=n)),
        "work_orders": _ns(rows(s, "select w.id, w.machine_id, m.name as machine, "
                                   "coalesce(w.opened_at, w.opened_on::timestamp at time zone 'UTC') as opened_at, "
                                   "w.description, w.failure_code from work_order w "
                                   "join machine m on m.id = w.machine_id "
                                   "where coalesce(w.opened_at, w.opened_on::timestamp at time zone 'UTC') >= :a "
                                   "order by opened_at desc limit :n", a=start, n=n)),
        "plc_changes": _ns(rows(s, "select c.machine_id, v.imported_at as created_at, exists(select 1 from moc_link l "
                                   "join moc_request r on r.id = l.moc_id where l.plc_change_id = c.id and r.status "
                                   "in ('approved', 'implemented', 'verified')) as reviewed from plc_change c "
                                   "join plc_version v on v.id = c.to_version_id where v.imported_at >= :a limit :n",
                                a=start, n=n)),
        "projects": _ns(rows(s, "select id, kind, line_id, machine_ids, status, due_date, completed_on, result "
                                "from project where status = 'done' and completed_on >= :d limit :n",
                             d=start.date(), n=n)),
        "line_tz": zones,
        "milestones": _ns(rows(s, "select p.kind as project_kind, p.line_id, m.due_date, m.done_on "
                                  "from project_milestone m join project p on p.id = m.project_id "
                                  "where m.due_date >= :d and p.status <> 'dropped' limit :n", d=start.date(), n=n)),
    }
    params = []
    for p in rows(s, "select id, machine_id, lsl, usl from process_parameter order by id limit :n",
                  n=MAX_PARAMETERS):
        specced = p.lsl is not None or p.usl is not None
        samples = process_params.load_samples(s, p.id, start=_midnight(first), end=end) if specced else []
        params.append(SimpleNamespace(machine_id=p.machine_id, lsl=p.lsl, usl=p.usl, samples=samples))
    out["parameters"] = params

    trust = []
    for r in rows(s, "select distinct line_id from connection where status = 'on' limit 200"):
        tz = zones.get(str(r.line_id))
        local_today = now.astimezone(_zone(tz)).date()
        for back in range(TRUST_DAYS):
            day = local_today - timedelta(days=back)
            a, b = _local_midnight(day, tz), min(_local_midnight(day + timedelta(days=1), tz), now)
            if a >= b:
                continue
            got = data_quality.line_inputs(s, r.line_id, a, b)
            if got.samples:
                trust.append(SimpleNamespace(line_id=str(r.line_id), day=day, start=a, end=b, inputs=got))
    out["trust_inputs"] = trust
    return out


# ---- custom KPIs ---------------------------------------------------------------------------

_CUSTOM_COLS = "key, name, definition, department_key, unit, direction, owner_kind, op, measures"


def custom_specs(s: TenantSession) -> list[dict[str, Any]]:
    got = rows(s, f"select {_CUSTOM_COLS} from kpi_custom order by created_at, key limit :n", n=MAX_CUSTOM)
    return [{**r._mapping, "measures": tuple(r.measures)} for r in got]


def create_custom(s: TenantSession, **spec: Any) -> str:
    """Save a custom KPI (owners and admins). The caller has validated it with ``rules.kpi_library``."""
    permissions.require_admin(s, "create a custom KPI")
    if len(custom_specs(s)) >= MAX_CUSTOM:
        raise StoreInvalidInput(f"A company can have {MAX_CUSTOM} custom KPIs", details={"field": "name"})
    key = f"custom_{uuid7().hex[-10:]}"
    execute(s, "insert into kpi_custom (tenant_id, key, name, definition, department_key, unit, direction, "
               "owner_kind, op, measures, created_by) values (:t, :key, :name, :definition, :department_key, :unit, "
               ":direction, :owner_kind, :op, :measures, :u)",
            t=s.tenant_id, key=key, u=s.user_id, **{**spec, "measures": list(spec["measures"])})
    return key


def delete_custom(s: TenantSession, key: str) -> None:
    permissions.require_admin(s, "delete a custom KPI")
    if not execute(s, "delete from kpi_custom where key = :k and tenant_id = :t", k=key, t=s.tenant_id):
        raise StoreNotFound(f"custom KPI {key} not found", details={"table": "kpi_custom", "id": key})
    execute(s, "delete from kpi_value where kpi_key = :k and tenant_id = :t", k=key, t=s.tenant_id)


# ---- values ---------------------------------------------------------------------------------

_UPSERT = text(
    "insert into kpi_value (tenant_id, kpi_key, owner_kind, owner_id, plant_id, department_key, grain, period_start, "
    "value, status, coverage_pct, feed_hint, parts, computed_at) values (:t, :kpi_key, :owner_kind, :owner_id, "
    ":plant_id, :department_key, :grain, :period_start, :value, :status, :coverage_pct, :feed_hint, "
    "cast(:parts as jsonb), now()) on conflict (tenant_id, kpi_key, owner_kind, owner_id, grain, period_start) "
    "do update set value = excluded.value, status = excluded.status, coverage_pct = excluded.coverage_pct, "
    "feed_hint = excluded.feed_hint, parts = excluded.parts, plant_id = excluded.plant_id, computed_at = now()")


def save_values(s: TenantSession, values: Sequence[Any]) -> int:
    """Replace the computed periods. A day with no data is not stored (its week says so)."""
    keep = [v for v in values if v.grain == "week" or v.value is not None]
    for grain in ("day", "week"):
        starts = [v.period_start for v in values if v.grain == grain]
        if starts:
            execute(s, "delete from kpi_value where tenant_id = :t and grain = :g and period_start >= :d",
                    t=s.tenant_id, g=grain, d=min(starts))
    batch = [dict(t=s.tenant_id, kpi_key=v.kpi_key, owner_kind=v.owner_kind, owner_id=v.owner_id,
                  plant_id=v.plant_id, department_key=v.department_key, grain=v.grain, period_start=v.period_start,
                  value=v.value, status=v.status, coverage_pct=v.coverage_pct, feed_hint=v.feed_hint[:500],
                  parts=json.dumps(dict(v.parts))) for v in keep]
    if batch:
        s.conn.execute(_UPSERT, batch)
    return len(batch)


_READ = ("select v.kpi_key, v.owner_kind, v.owner_id, v.plant_id, v.department_key, v.grain, v.period_start, v.value, "
         "v.status, v.coverage_pct, v.feed_hint, v.parts, coalesce(l.name, m.name, p.name, '') as owner_name "
         "from kpi_value v left join line l on v.owner_kind = 'line' and l.id = v.owner_id "
         "left join machine m on v.owner_kind = 'machine' and m.id = v.owner_id "
         "left join plant p on v.owner_kind = 'department' and p.id = v.plant_id")
#: a line or machine that was deleted (or is another tenant's) is not shown
_VISIBLE = ("(v.owner_kind not in ('line', 'machine') or l.id is not null or m.id is not null)")


def _value(r: Any) -> KpiValue:
    name = r.owner_name or ("Company" if r.owner_kind == "department" else "")
    parts = r.parts if isinstance(r.parts, dict) else json.loads(r.parts or "{}")
    return KpiValue(r.kpi_key, r.owner_kind, str(r.owner_id), r.period_start, r.value, r.status, r.coverage_pct,
                    r.feed_hint, r.grain, None if r.plant_id is None else str(r.plant_id), r.department_key, name,
                    parts)


def latest(s: TenantSession, *, kpi_key: Optional[str] = None, owners: Optional[Sequence[tuple[str, str]]] = None,
           department: Optional[tuple[str, Optional[str]]] = None, limit: int = MAX_ROWS) -> list[KpiValue]:
    """Per KPI and owner: this week's value, or last week's when this week has no data yet."""
    where, params = [_VISIBLE, "v.grain = 'week'"], {"n": limit}
    where.append("v.period_start >= (select coalesce(max(period_start), current_date) - 7 from kpi_value "
                 "where grain = 'week')")
    if kpi_key is not None:
        where.append("v.kpi_key = :k")
        params["k"] = kpi_key
    if owners is not None:
        where.append("v.owner_kind || ':' || v.owner_id::text = any(:o)")
        params["o"] = [f"{k}:{i}" for k, i in owners]
    if department is not None:
        where.append("v.department_key = :dk and v.plant_id is not distinct from cast(:dp as uuid)")
        params["dk"], params["dp"] = department
    got = rows(s, f"select distinct on (x.kpi_key, x.owner_kind, x.owner_id) x.* from ({_READ} where "
                  f"{' and '.join(where)}) x order by x.kpi_key, x.owner_kind, x.owner_id, (x.value is null), "
                  "x.period_start desc limit :n", **params)
    return [_value(r) for r in got]


def kpi_series(s: TenantSession, kpi_key: str, owner_kind: str, owner_id: str | UUID, weeks: int = 4
               ) -> list[KpiValue]:
    """The newest ``weeks`` weekly values of one owner, oldest first."""
    got = rows(s, f"{_READ} where {_VISIBLE} and v.kpi_key = :k and v.owner_kind = :ok and v.owner_id = :o "
                  "and v.grain = 'week' order by v.period_start desc limit :n",
               k=kpi_key, ok=owner_kind, o=UUID(str(owner_id)), n=max(1, min(int(weeks), 104)))
    return [_value(r) for r in reversed(got)]


def kpis_for(s: TenantSession, user_id: str | UUID, org: Any = None) -> list[KpiValue]:
    """The latest values of what the person owns (``owned_by``, brief 223): lines, machines and their department."""
    org = org if org is not None else _module("org")
    if org is None:
        return []
    owned = _call(org.owned_by, s, user_id)
    places = [(o.kind, str(o.target_id)) for o in owned if o.kind in ("line", "machine")]
    out = latest(s, owners=places) if places else []
    wanted = {str(o.target_id) for o in owned if o.kind == "department"}
    if wanted:
        dept = _call(org.department_of, s, user_id)
        if dept is not None and str(dept.id) in wanted:
            plant = None if dept.plant_id is None else str(dept.plant_id)
            out += latest(s, department=(dept.key, plant))
    return out


# ---- the worker -----------------------------------------------------------------------------

def targets(ss: ServiceSession, limit: int = 5000) -> list[tuple[UUID, UUID]]:
    """(tenant, an admin to act as) for every company with at least one line."""
    return [(r.tenant_id, r.admin_id) for r in rows(
        ss, "select x.tenant_id, (select m.user_id from tenant_member m where m.tenant_id = x.tenant_id "
            "and m.role in ('owner', 'admin') order by (m.role = 'owner') desc, m.user_id limit 1) as admin_id "
            "from (select distinct tenant_id from line) x where exists (select 1 from tenant_member m "
            "where m.tenant_id = x.tenant_id and m.role in ('owner', 'admin')) order by x.tenant_id limit :n",
        n=max(1, min(int(limit), 5000)))]


def computed_at(s: TenantSession) -> Optional[datetime]:
    r = one_or_none(s, "select max(computed_at) as at from kpi_value")
    return r.at if r is not None else None


__all__ = ["KpiValue", "computed_at", "create_custom", "custom_specs", "delete_custom", "goal_statuses",
           "kpi_series", "kpis_for", "latest", "load_data", "save_values", "targets", "work_counts"]
