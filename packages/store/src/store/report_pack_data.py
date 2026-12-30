"""What the four report packs read (brief 244). Every read here is one the pages already make, read in the RECIPIENT'S
session (row-level security) and through the org chart (brief 223), so a pack holds the same numbers as the page.

The rules this module needs (the line card, the pilot checklist, a project's saved result) belong to ``rules``, a sibling
library, so the caller hands them in as ``Rules``. Nothing is computed here that a page does not also compute. Read-only
toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional, Sequence
from uuid import UUID

from . import department_work, goals, kpi_values, my_lines, rollup
from ._sql import one_or_none, rows

MAX_LINES = 60
DEPT_KPIS = ("oee", "downtime_minutes", "mttr", "first_pass_yield")
PLANT_KPIS = ("oee", "downtime_minutes", "cost_of_downtime")
KPI_LABEL = {"oee": "OEE", "downtime_minutes": "Downtime", "mttr": "MTTR", "first_pass_yield": "First pass yield",
             "cost_of_downtime": "Cost of downtime"}
KPI_UNIT = {"oee": "%", "downtime_minutes": "min", "mttr": "min", "first_pass_yield": "%", "cost_of_downtime": "cost"}


@dataclass(frozen=True)
class Rules:
    """The rule functions the glue passes in from ``rules`` (the service imports both libraries, this module neither)."""
    card: Callable[[Any, datetime], dict[str, Any]]                 # rules.my_lines.card
    result_facts: Callable[..., tuple]                              # rules.my_team.result_facts
    pilot_check: Callable[[Any], Any]                               # rules.pilot_ready.check
    pilot_input: Callable[..., Any]                                 # rules.pilot_ready.PilotReadyInput
    pilot_status: Callable[..., str]                                # rules.pilot_ready.line_status
    trust: Callable[[Any, UUID, datetime], tuple[int, int]]         # (trusted KPIs, total) of a line, the 214 check
    goal_rules: Any = None                                          # rules.goals


# ---- who could be named ----------------------------------------------------------------------------------------------

def scope_inputs(s: Any, org: Any) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """(line id, its owners) for every line the session can read, and every person in the org chart."""
    lines = [(str(r.id), [str(u) for u in org.owners_of("line", str(r.id))]) for r in rows(
        s, "select id from line where tenant_id = :t order by id limit 2000", t=s.tenant_id)]
    return lines, [str(p) for p in getattr(org, "people", {})]


def recipient(org: Any, user_id: str) -> dict[str, Any]:
    found = getattr(org, "people", {}).get(str(user_id))
    return {"user_id": str(user_id), "name": getattr(found, "name", None) or ""}


# ---- line owner ---------------------------------------------------------------------------------------------------------

def line_cards(s: Any, org: Any, line_ids: Sequence[str], now: datetime, rules: Rules) -> list[dict[str, Any]]:
    """The cards /my-lines shows, in the page's order (``rules.my_lines.rank``)."""
    cards = [rules.card(my_lines.line_facts(s, org, ln, now=now), now) for ln in my_lines.lines(s, list(line_ids)[:MAX_LINES])]
    return sorted(cards, key=lambda c: (-c["score"], c["name"].lower(), c["line_id"]))


def owner_data(s: Any, org: Any, user_id: str, now: datetime, rules: Rules) -> list[dict[str, Any]]:
    return line_cards(s, org, my_lines.owned_line_ids(org, user_id), now, rules)


# ---- department ---------------------------------------------------------------------------------------------------------

def _plants(s: Any) -> list[tuple[str, str]]:
    return rollup.plants(s)


def _queue(s: Any, department_key: str, since: datetime, now: datetime) -> dict[str, Any]:
    total = {"opened": 0, "closed": 0, "open": 0, "breached": 0}
    for pid, _ in _plants(s):
        got = department_work.work_counts(s, department_key, UUID(pid), since, now=now)
        for k in total:
            total[k] += int(got[k])
    return total


def _dept_kpis(s: Any, department_key: str, plant_ids: Sequence[Optional[str]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pid in plant_ids:
        for v in kpi_values.latest(s, department=(department_key, pid)):
            out.setdefault(v.kpi_key, v)
    return out


def department_data(s: Any, org: Any, user_id: str, now: datetime, rules: Rules, *, period_start: date) -> dict[str, Any]:
    dept = org.department_of(user_id)
    if dept is None:
        return {}
    plants = [pid for pid, _ in _plants(s)]
    admin = one_or_none(s, "select cast(:t as uuid) in (select my_admin_tenant_ids()) as ok", t=s.tenant_id).ok
    g = goals.Goals(goals.SqlRepo(s), rules=rules.goal_rules, org=org, actor=s.user_id, is_admin=bool(admin))
    period = g.current_period()
    current = _dept_kpis(s, dept.key, [None, *plants])
    mine = []
    for goal in g.visible_goals(None if period is None else period.id):
        if goal.owner_kind != "department" or str(goal.owner_id) != str(dept.id):
            continue
        v = current.get(goal.kpi_key) if goal.kpi_key else None
        mine.append({"id": str(goal.id), "title": goal.title, "kpi": goal.kpi_key, "unit": goal.unit, "target": goal.target,
                     "value": None if v is None else v.value, "data_status": None if v is None else v.status,
                     "status": goal.status, "href": f"/goals?goal={goal.id}"})
    since = datetime.combine(period_start, datetime.min.time(), tzinfo=now.tzinfo)
    line_ids = [lid for lid, owners in scope_inputs(s, org)[0] if any(
        (d := org.department_of(o)) is not None and d.key == dept.key for o in owners)]
    risky = []
    for c in line_cards(s, org, line_ids, now, rules):
        for item in c["projects_at_risk"]["items"]:
            risky.append({"title": item["title"], "detail": f"{c['name']}: {item['detail']}", "href": item["href"],
                          "line_id": c["line_id"]})
    return {"department": {"key": dept.key, "name": dept.name}, "goals": mine, "queue": _queue(s, dept.key, since, now),
            "projects_at_risk": risky}


# ---- plant --------------------------------------------------------------------------------------------------------------

def _kpi_cells(values: dict[str, Any], keys: Sequence[str]) -> list[dict[str, Any]]:
    out = []
    for k in keys:
        v = values.get(k)
        out.append({"kpi": k, "label": KPI_LABEL[k], "unit": KPI_UNIT[k], "value": None if v is None else v.value,
                    "status": None if v is None else v.status})
    return out


def plant_data(s: Any, org: Any, now: datetime, rules: Rules, *, period_start: date, period_end: date,
               plant_id: Optional[str] = None) -> dict[str, Any]:
    plants = _plants(s)
    pid, pname = next(((i, n) for i, n in plants if i == plant_id), plants[0] if plants else (None, "Plant"))
    since = datetime.combine(period_start, datetime.min.time(), tzinfo=now.tzinfo)
    plant_values = {v.kpi_key: v for v in kpi_values.latest(s, owners=[("plant", pid)])} if pid else {}
    departments = []
    for d in org.departments:
        if d.hidden:
            continue
        values = _dept_kpis(s, d.key, [None, pid] if pid else [None])
        queue = {k: 0 for k in ("opened", "closed", "open", "breached")}
        if pid:
            got = department_work.work_counts(s, d.key, UUID(pid), since, now=now)
            queue = {k: int(got[k]) for k in queue}
        departments.append({"key": d.key, "name": d.name, "kpis": _kpi_cells(values, DEPT_KPIS[:2]), "queue": queue})
    cost = plant_values.get("cost_of_downtime")
    wins = []
    for ln in (rows(s, "select id, name from line where plant_id = :p order by name, id limit :n", p=UUID(pid), n=MAX_LINES)
               if pid else []):
        for p in my_lines.projects(s, str(ln.id), since=period_start):
            if p.completed_on is None or not (period_start <= p.completed_on <= period_end) or not p.result:
                continue
            label, minutes, _ = rules.result_facts(p.result, p.actual_cost, None)
            if label == "improved":
                wins.append({"title": p.title, "line_id": str(ln.id), "minutes_per_day": minutes, "href": f"/projects/{p.id}",
                             "detail": f"{ln.name}, finished {p.completed_on.isoformat()}"})
    return {"plant": {"id": pid, "name": pname}, "plant_kpis": _kpi_cells(plant_values, ("oee", "downtime_minutes")),
            "departments": departments, "wins": wins,
            "cost_of_downtime": {"value": None if cost is None else cost.value, "status": None if cost is None else cost.status,
                                 "note": None if cost is not None and cost.value is not None else
                                 "Set the plant's downtime cost per hour to see this."}}


# ---- pilot --------------------------------------------------------------------------------------------------------------

def _day(v: Any) -> Optional[date]:
    """The UTC day of a timestamp (the database session's time zone must not move the date)."""
    if v is None or not isinstance(v, datetime):
        return v
    return (v.astimezone(timezone.utc) if v.tzinfo else v).date()


def pilot_data(s: Any, org: Any, line_ids: Sequence[str], now: datetime, rules: Rules) -> dict[str, Any]:
    today = now.date()
    out = []
    for lid in list(line_ids)[:MAX_LINES]:
        line = one_or_none(s, "select l.name from line l where l.id = :l", l=UUID(lid))
        if line is None:
            continue
        st = one_or_none(s, "select count(*) as n, min(started_at) as a, max(started_at) as b, count(*) filter (where "
                            "nullif(btrim(coalesce(reason_code, '')), '') is not null or nullif(btrim(coalesce(reason_text, '')), '') "
                            "is not null) as r from downtime_counted where line_id = :l and not planned", l=UUID(lid))
        owners = [r.n for r in rows(
            s, "select distinct coalesce(pe.name, pos.title) as n from org_ownership o join org_position pos on pos.id = o.position_id "
               "left join org_person pe on pe.tenant_id = pos.tenant_id and pe.id = pos.person_id "
               "where o.tenant_id = :t and o.kind = 'line' and o.target_id = :ls order by 1 limit 5", t=s.tenant_id, ls=lid)]
        shifts = one_or_none(s, "select coalesce(max(jsonb_array_length(shifts)), 0) as n from line_shift_calendar where line_id = :l",
                             l=UUID(lid)).n
        lock = one_or_none(s, "select locked_at from pilot_baseline_lock where line_id = :l", l=UUID(lid))
        sig = one_or_none(s, "select min(sg.ts) as ts from (select tenant_id, connection_id, ts from connection_signal_all union all "
                             "select tenant_id, connection_id, hour from connection_data_hour) sg join connection c on c.id = sg.connection_id "
                             "and c.tenant_id = sg.tenant_id where c.line_id = :l", l=UUID(lid))
        win = one_or_none(s, "select r.summary, r.confirmed_at from pilot_result r join pilot p on p.id = r.pilot_id and "
                             "p.tenant_id = r.tenant_id where p.line_id = :l and r.confirmed_at is not null "
                             "order by r.confirmed_at, r.id limit 1", l=UUID(lid))
        trusted, total = rules.trust(s, UUID(lid), now)
        first_stop = _day(st.a)
        firsts = [d for d in (first_stop, _day(sig.ts if sig else None)) if d is not None]
        result = rules.pilot_check(rules.pilot_input(
            today=today, stop_count=int(st.n or 0), first_stop=first_stop, last_stop=_day(st.b), stops_with_reason=int(st.r or 0),
            owners=tuple(owners), kpis_trusted=trusted, kpis_total=total, shift_count=int(shifts or 0),
            baseline_locked_on=_day(lock.locked_at) if lock else None))
        first = min(firsts) if firsts else None
        out.append({"line_id": lid, "name": line.name, "passed": result.passed, "total": result.total,
                    "status": rules.pilot_status(result, has_data=first is not None),
                    "days_since_first_data": None if first is None else max(0, (today - first).days),
                    "items": [{"title": i.title, "passed": i.passed, "number": i.number, "fix": i.fix} for i in result.items],
                    "first_win": win.summary if win else None, "first_win_at": _day(win.confirmed_at).isoformat() if win else None})
    return {"lines": out}


def pilot_line_ids(s: Any, org: Any, scope_line_ok: Callable[[str], bool]) -> list[str]:
    """Lines with a pilot (or any pilot data) that the recipient can open."""
    got = rows(s, "select distinct l.id from line l where l.tenant_id = :t and (exists (select 1 from pilot p where p.line_id = l.id) "
                  "or exists (select 1 from pilot_baseline_lock b where b.line_id = l.id) or exists (select 1 from connection c "
                  "where c.line_id = l.id)) order by l.id limit :n", t=s.tenant_id, n=MAX_LINES * 4)
    return [str(r.id) for r in got if scope_line_ok(str(r.id))][:MAX_LINES]


def payload(s: Any, org: Any, uid: str, pack_key: str, now: datetime, period: dict[str, str], rules: Rules, *,
            line_ok: Callable[[str], bool]) -> Any:
    """What ``reports.packs.build_pack`` takes for this pack, read as the session's user."""
    start, end = date.fromisoformat(period["start"]), date.fromisoformat(period["end"])
    if pack_key == "line_owner_weekly":
        return owner_data(s, org, uid, now, rules)
    if pack_key == "department_weekly":
        return department_data(s, org, uid, now, rules, period_start=start)
    if pack_key == "plant_monthly":
        return plant_data(s, org, now, rules, period_start=start, period_end=end)
    if pack_key == "pilot_weekly":
        return pilot_data(s, org, pilot_line_ids(s, org, line_ok), now, rules)
    raise ValueError(f"unknown pack {pack_key}")


def pilot_trust(s: Any, line_id: UUID, now: datetime, assess: Callable[..., Any]) -> tuple[int, int]:
    """KPIs of the line rated trusted by the data-quality check (214), of the line's KPIs. 0 of 0 when nothing is monitored.
    ``assess`` is ``rules.data_quality.assess_inputs``."""
    from . import data_quality

    inputs = data_quality.line_inputs(s, line_id, now - timedelta(hours=24), now + timedelta(minutes=10))
    if not inputs.connection_ids:
        return 0, 0
    a = assess(inputs, start=now - timedelta(hours=24), end=now, now=now)
    return sum(1 for x in a.kpis.values() if x.status == "trusted"), len(a.kpis)


__all__ = ["Rules", "payload", "pilot_trust", "department_data", "line_cards", "owner_data", "pilot_data", "pilot_line_ids", "plant_data", "recipient",
           "scope_inputs"]
