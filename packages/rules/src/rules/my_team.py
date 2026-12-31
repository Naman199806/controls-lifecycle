"""Manager views (brief 226): subtree roll-ups, the slip rules and who may see what. Fixed rules, no AI.

Every function takes a ``reader``: an object with the org (223), KPI (224) and goal (225) functions of
``docs/org-contract.md`` plus the project and ticket reads (see ``store.manager_views.Readers``). This module
does no I/O of its own. User ids are strings.

Slips, each with its reason:
* a goal whose last 2 check-ins both say off track;
* a KPI worse than the week before, 3 weeks running (needs 4 weekly values and a known direction);
* no check-in from a person with goals for 3 weeks.

Visibility: a person is opened only by someone above them on the solid line (or an admin / operations). A
dotted-line owner sees the work on their line or project and nothing else. Lists are in name order: people are
never ranked.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable, Optional

OFF_TRACK_RUN = 2
WORSE_WEEKS = 3
CHECKIN_DAYS = 21
DEFAULT_SINCE_DAYS = 30
PAGE = 100
MAX_PEOPLE = 500
GOAL_STATUSES = ("on_track", "at_risk", "off_track")
CLOSED_TICKET = ("done", "verified")
OPEN_PROJECT = ("idea", "planned", "in_progress")
LEADERSHIP = "plant_leadership"


class NotVisible(Exception):
    """The person is not below the viewer. Answered like a person who does not exist."""


class NotFound(Exception):
    pass


class Forbidden(Exception):
    pass


# ---- small helpers -----------------------------------------------------------------------------------------------

def _day(v: Any) -> Optional[date]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _iso(v: Any) -> Optional[str]:
    d = _day(v)
    return d.isoformat() if d else None


def _checkin_day(c: Any) -> Optional[date]:
    for name in ("created_at", "on", "period_start"):
        v = getattr(c, name, None)
        if v is not None:
            return _day(v)
    return None


def _newest_first(checkins: Iterable[Any]) -> list[Any]:
    return sorted(checkins, key=lambda c: str(getattr(c, "created_at", None) or _checkin_day(c) or ""), reverse=True)


def _num(v: float) -> str:
    return f"{round(float(v), 2):g}"


class _Cache:
    """Each org and goal question is asked once per request."""

    def __init__(self, reader: Any):
        self.r = reader
        self._memo: dict[tuple, Any] = {}

    def __getattr__(self, name: str) -> Any:
        fn = getattr(self.r, name)

        def call(*args: Any, **kw: Any) -> Any:
            key = (name, *(tuple(a) if isinstance(a, (list, set)) else a for a in args), *sorted(kw.items()))
            if key not in self._memo:
                self._memo[key] = fn(*args, **kw)
            return self._memo[key]

        return call


def _cached(reader: Any) -> Any:
    return reader if isinstance(reader, _Cache) else _Cache(reader)


def home_plant(r: Any, user_id: str) -> Optional[str]:
    return _position(r, user_id)[0]


def leaders_of(r: Any, user_id: str) -> list[str]:
    """My managers up the solid line, nearest first."""
    out: list[str] = []
    at = r.manager_of(user_id)
    while at is not None and str(at) not in out and str(at) != user_id and len(out) < 12:
        out.append(str(at))
        at = r.manager_of(str(at))
    return out


def ensure_open(r: Any, viewer: str, person: str) -> None:
    if not can_open(r, viewer, person):
        raise NotVisible(person)


def under(r: Any, user_id: str, direct_only: bool = False) -> list[str]:
    return [u for u in dict.fromkeys(str(x) for x in r.subtree(user_id, direct_only=direct_only))
            if u != user_id][:MAX_PEOPLE]


def can_open(r: Any, viewer: str, person: str) -> bool:
    return viewer != person and (r.is_company_viewer(viewer) or person in under(r, viewer))


def library_def(key: str) -> Any:
    """The KPI definition from brief 224's library (name, unit, direction); None until it is installed."""
    try:
        from rules import kpi_library
    except ImportError:
        return None
    get = getattr(kpi_library, "get_def", None)
    return get(key) if get else None


def result_facts(result: Any, actual_cost: Any, cost_per_hour: Any) -> tuple[Optional[str], Optional[float], Optional[float]]:
    """(label, minutes a day, value a year) of a finished project's saved result (rules.project_impact)."""
    from rules.project_impact import Impact, payback

    impact = Impact.model_validate(result)
    pb = payback(impact, actual_cost=None if actual_cost is None else float(actual_cost),
                 downtime_cost_per_hour=None if cost_per_hour is None else float(cost_per_hour))
    return impact.label, pb.minutes_gained_per_day, pb.value_per_year


# ---- goals, KPIs, slips ------------------------------------------------------------------------------------------

def goal_title(r: Any, g: Any, projects: Optional[dict[str, Any]] = None) -> str:
    project = (projects or {}).get(str(g.project_id)) if getattr(g, "project_id", None) else None
    d = r.kpi_def(g.kpi_key) if g.kpi_key else None
    if d is not None:
        return d.name
    if project is not None:
        return project.title
    return (g.kpi_key or "Goal").replace("_", " ")


def goal_counts(goals: Iterable[Any]) -> dict[str, int]:
    out = {k: 0 for k in GOAL_STATUSES}
    for g in goals:
        if g.status in out:
            out[g.status] += 1
    return out


def goal_slip(g: Any, title: str, checkins: list[Any]) -> Optional[str]:
    recent = _newest_first(checkins)[:OFF_TRACK_RUN]
    if g.status == "proposed" or len(recent) < OFF_TRACK_RUN or any(c.status != "off_track" for c in recent):
        return None
    days = " and ".join(sorted(_iso(_checkin_day(c)) or "?" for c in recent))
    return f"{title}: off track {OFF_TRACK_RUN} check-ins running ({days})"


def weekly_values(series: Iterable[Any]) -> list[Optional[float]]:
    """The latest value of each ISO week, oldest first. A missing week is a None: it breaks a run."""
    weeks: dict[date, Optional[float]] = {}
    for v in sorted(series, key=lambda x: _day(x.period_start)):
        d = _day(v.period_start)
        weeks[d - timedelta(days=d.weekday())] = None if v.value is None else float(v.value)
    if not weeks:
        return []
    first, last = min(weeks), max(weeks)
    return [weeks.get(first + timedelta(weeks=i)) for i in range((last - first).days // 7 + 1)]


def kpi_slip(name: str, direction: Optional[str], series: Iterable[Any]) -> Optional[str]:
    last = weekly_values(series)[-(WORSE_WEEKS + 1):]
    if direction not in ("up", "down") or len(last) <= WORSE_WEEKS or any(v is None for v in last):
        return None
    worse = all((b < a) if direction == "up" else (b > a) for a, b in zip(last, last[1:]))
    if not worse:
        return None
    return f"{name}: worse {WORSE_WEEKS} weeks running ({', '.join(_num(v) for v in last)})"


def checkin_slip(goals: list[Any], log: dict[str, list[Any]], today: date) -> Optional[str]:
    active = [g for g in goals if g.status != "proposed"]
    if not active:
        return None
    days = [d for g in active for c in log.get(str(g.id), []) if (d := _checkin_day(c))]
    if not days:
        return f"No check-in in 3 weeks (none yet on {len(active)} goal(s))"
    if (today - max(days)).days <= CHECKIN_DAYS:
        return None
    return f"No check-in in 3 weeks (last {max(days).isoformat()})"


def _log(r: Any, goals: Iterable[Any]) -> dict[str, list[Any]]:
    return {str(g.id): list(r.checkins(g.id)) for g in goals}


def _kpi_key(v: Any) -> tuple[str, str, str]:
    return v.kpi_key, v.owner_kind, str(v.owner_id)


def _kpi_slip_of(r: Any, v: Any) -> Optional[str]:
    d = r.kpi_def(v.kpi_key)
    if d is None:
        return None
    return kpi_slip(d.name, d.direction, r.kpi_series(v.kpi_key, v.owner_kind, v.owner_id, weeks=WORSE_WEEKS + 1))


def slips_of(r: Any, user_id: str, today: date) -> list[dict[str, Any]]:
    goals = r.goals_for(user_id)
    log = _log(r, goals)
    out = []

    def add(kind: str, reason: str, ref: str) -> None:
        out.append({"user_id": user_id, "name": r.name_of(user_id), "kind": kind, "reason": reason, "ref": ref})

    for g in goals:
        if (why := goal_slip(g, goal_title(r, g), log[str(g.id)])):
            add("goal_off_track", why, str(g.id))
    for v in r.kpis_for(user_id):
        if (why := _kpi_slip_of(r, v)):
            add("kpi_worsening", why, ":".join(_kpi_key(v)))
    if (why := checkin_slip(goals, log, today)):
        add("no_checkin", why, user_id)
    return out


# ---- projects and tickets ----------------------------------------------------------------------------------------

def overdue(t: Any, today: date) -> bool:
    return t.status not in CLOSED_TICKET and t.due_on is not None and _day(t.due_on) < today


def project_health(p: Any, today: date) -> tuple[bool, Optional[str], Optional[str]]:
    """(overdue, health, why it is at risk). The owner's latest post wins; an open project past its date is at risk."""
    open_ = p.status in OPEN_PROJECT
    late = open_ and p.due_date is not None and _day(p.due_date) < today
    post = p.health if open_ else None
    if post in ("at_risk", "off_track"):
        why = f"Owner posted {post.replace('_', ' ')} on {_iso(p.health_at)}"
        return late, post, why + (f": {p.health_note}" if p.health_note else "")
    if late:
        return late, "at_risk", f"Overdue since {_iso(p.due_date)}"
    return late, post, None


def _at_risk(p: Any, today: date) -> bool:
    return project_health(p, today)[2] is not None


def _project_out(r: Any, p: Any, today: date, goals: list[dict[str, str]], via: str) -> dict[str, Any]:
    late, health, why = project_health(p, today)
    owner = str(p.owner_id)
    dept = r.department_of(owner)
    return {"id": str(p.id), "title": p.title, "line_id": str(p.line_id), "line_name": p.line_name,
            "owner_id": owner, "owner_name": r.name_of(owner), "department": dept.name if dept else None,
            "status": p.status, "start_date": _iso(p.start_date), "due_date": _iso(p.due_date), "overdue": late,
            "health": health, "risk_reason": why, "goals": goals, "via": via}


def dotted_slice(r: Any, viewer: str) -> list[tuple[str, str, str]]:
    return [(str(u), d.target_kind, str(d.target_id)) for u, d in r.dotted_into(viewer)]


def _on_target(kind: str, target: str, *, project_id: Any = None, line_id: Any = None) -> bool:
    """Is this piece of work on the dotted target? Areas have no link to projects or tickets yet, so show none."""
    if kind == "project":
        return project_id is not None and str(project_id) == target
    return kind == "line" and str(line_id) == target


def projects_under(r: Any, viewer: str, *, today: date) -> dict[str, Any]:
    r = _cached(r)
    people = under(r, viewer)
    found = {str(p.id): (p, "subtree") for p in r.projects_of(people)}
    for person, kind, target in dotted_slice(r, viewer):
        for p in r.projects_of([person]):
            if _on_target(kind, target, project_id=p.id, line_id=p.line_id):
                found.setdefault(str(p.id), (p, "dotted"))
    goals: dict[str, list[dict[str, str]]] = {}
    for person in [viewer, *people]:
        for g in r.goals_for(person):
            if g.project_id:
                title = goal_title(r, g, {pid: p for pid, (p, _) in found.items()})
                goals.setdefault(str(g.project_id), []).append({"id": str(g.id), "title": title})
    items = [_project_out(r, p, today, goals.get(pid, []), via) for pid, (p, via) in found.items()]
    return {"projects": sorted(items, key=lambda x: (x["title"].lower(), x["id"]))}


# ---- my team -----------------------------------------------------------------------------------------------------

def _position(r: Any, user_id: str) -> tuple[Optional[str], Optional[str], str]:
    """(plant id, level, title). The position is optional: without it the department's plant is used."""
    pos, dept = r.position_of(user_id), r.department_of(user_id)
    plant = getattr(pos, "plant_id", None) or getattr(dept, "plant_id", None)
    return (str(plant) if plant else None), getattr(pos, "level", None), getattr(pos, "title", "") or ""


def _person_row(r: Any, user_id: str, today: date) -> dict[str, Any]:
    goals = r.goals_for(user_id)
    days = [d for g in goals for c in r.checkins(g.id) if (d := _checkin_day(c))]
    kpis = []
    for v in r.kpis_for(user_id):
        d = r.kpi_def(v.kpi_key)
        kpis.append({"key": v.kpi_key, "name": d.name if d else v.kpi_key.replace("_", " "), "unit": d.unit if d else "",
                     "value": None if v.value is None else float(v.value), "status": v.status,
                     "feed_hint": v.feed_hint or ""})
    kpis.sort(key=lambda k: (k["status"] == "no_data", k["name"]))
    plant, level, title = _position(r, user_id)
    dept = r.department_of(user_id)
    return {"user_id": user_id, "name": r.name_of(user_id), "title": title, "level": level, "plant_id": plant,
            "department": dept.name if dept else None, "department_id": str(dept.id) if dept else None,
            "reports": len(under(r, user_id, direct_only=True)), "goals": goal_counts(goals), "kpis": kpis[:3],
            "projects_at_risk": sum(_at_risk(p, today) for p in r.projects_of([user_id])),
            "overdue_tickets": sum(overdue(t, today) for t in r.tickets_of([user_id])),
            "last_checkin": _iso(max(days)) if days else None}


def _by_name(r: Any, ids: Iterable[str]) -> list[str]:
    return sorted(ids, key=lambda u: (r.name_of(u).lower(), u))


def team(r: Any, viewer: str, *, today: date, manager_id: Optional[str] = None, scope: str = "direct",
         department: Optional[str] = None, plant: Optional[str] = None, level: Optional[str] = None,
         cursor: Optional[str] = None, limit: int = PAGE) -> dict[str, Any]:
    r = _cached(r)
    manager = manager_id or viewer
    if manager != viewer and not can_open(r, viewer, manager):
        raise NotVisible(manager)
    people = under(r, manager, direct_only=scope != "all")
    departments, plants, levels, matched = {}, set(), set(), []
    for u in people:
        dept, (p, lvl, _) = r.department_of(u), _position(r, u)
        if dept:
            departments[str(dept.id)] = dept.name
        plants.update([p] if p else [])
        levels.update([lvl] if lvl else [])
        if ((department is None or (dept and str(dept.id) == department)) and (plant is None or p == plant)
                and (level is None or lvl == level)):
            matched.append(u)
    matched = _by_name(r, matched)
    start = matched.index(cursor) + 1 if cursor in matched else 0
    page = matched[start:start + limit]
    dotted = []
    if manager == viewer:
        for person, kind, target in dotted_slice(r, viewer):
            if person in people:
                continue
            dotted.append({
                "user_id": person, "name": r.name_of(person), "target_kind": kind, "target_id": target,
                "projects": [{"id": str(p.id), "title": p.title} for p in r.projects_of([person])
                             if _on_target(kind, target, project_id=p.id, line_id=p.line_id)],
                "overdue_tickets": sum(overdue(t, today) and _on_target(kind, target, line_id=t.line_id)
                                       for t in r.tickets_of([person]))})
    return {"manager_id": manager, "manager_name": r.name_of(manager), "scope": scope, "total": len(matched),
            "rows": [_person_row(r, u, today) for u in page],
            "next_cursor": page[-1] if start + limit < len(matched) else None, "dotted": dotted,
            "departments": [{"id": k, "name": v} for k, v in sorted(departments.items(), key=lambda x: x[1])],
            "plants": sorted(plants), "levels": sorted(levels)}


# ---- department roll-ups -----------------------------------------------------------------------------------------

def _aggregate(r: Any, people: list[str], today: date) -> dict[str, Any]:
    """Goals, KPIs and slips of one group. KPIs are counted per owner, never averaged."""
    goals: dict[str, Any] = {}
    values: dict[tuple, Any] = {}
    slips: dict[tuple, dict[str, Any]] = {}
    for u in _by_name(r, people):
        goals.update({str(g.id): g for g in r.goals_for(u)})
        for v in r.kpis_for(u):
            values.setdefault(_kpi_key(v), v)
        for s in slips_of(r, u, today):
            slips.setdefault((s["kind"], s["ref"]), s)        # two owners of one line: one slip
    kpis: dict[str, dict[str, Any]] = {}
    for v in values.values():
        d = r.kpi_def(v.kpi_key)
        k = kpis.setdefault(v.kpi_key, {"key": v.kpi_key, "name": d.name if d else v.kpi_key.replace("_", " "),
                                        "unit": d.unit if d else "", "owners": 0, "worsening": 0, "no_data": 0})
        k["owners"] += 1
        k["no_data"] += v.status == "no_data"
        k["worsening"] += _kpi_slip_of(r, v) is not None
    return {"people": len(people), "goals": goal_counts(goals.values()),
            "kpis": sorted(kpis.values(), key=lambda k: k["name"]), "slips": list(slips.values())}


def _group(r: Any, people: Iterable[str]) -> list[tuple[Any, list[str]]]:
    got: dict[str, tuple[Any, list[str]]] = {}
    for u in people:
        d = r.department_of(u)
        if d is not None and not getattr(d, "hidden", False):
            got.setdefault(str(d.id), (d, []))[1].append(u)
    return sorted(got.values(), key=lambda x: x[0].name)


def rollup(r: Any, viewer: str, *, today: date) -> dict[str, Any]:
    r = _cached(r)
    departments, slips = [], []
    for dept, people in _group(r, under(r, viewer)):
        agg = _aggregate(r, people, today)
        found = agg.pop("slips")
        departments.append({"id": str(dept.id), "name": dept.name, "slips": len(found), **agg})
        slips += [{**s, "department": dept.name} for s in found]
    return {"departments": departments, "slips": slips}


def _members(r: Any) -> list[str]:
    return [str(u) for u in r.members()][:MAX_PEOPLE]


def _leads(r: Any, viewer: str, plant: Optional[str]) -> bool:
    """Plant leadership of this plant (or company-level leadership), or an admin / operations."""
    if r.is_company_viewer(viewer):
        return True
    dept = r.department_of(viewer)
    if dept is None or dept.key != LEADERSHIP:
        return False
    mine = _position(r, viewer)[0]
    return mine is None or mine == plant


def _scope(r: Any, viewer: str, department_id: str, plant_id: Optional[str]) -> tuple[Any, list, Optional[str], bool, set]:
    """What :func:`department` shows this viewer: the department, its members, which plant, all of it or their own
    people. Raises when they see none of it."""
    dept = next((d for d in r.departments() if d is not None and str(d.id) == department_id), None)
    if dept is None:
        raise NotFound(department_id)
    members = [u for u in _members(r) if (d := r.department_of(u)) is not None and str(d.id) == department_id]
    plant = str(dept.plant_id) if dept.plant_id else None
    if plant is None:                       # a company-wide department: one plant's people for that plant's page
        mine = r.department_of(viewer)
        plant = plant_id or (_position(r, viewer)[0] if mine is not None and mine.key == LEADERSHIP else None)
        if plant is not None:
            members = [u for u in members if _position(r, u)[0] == plant]
    whole = _leads(r, viewer, plant)
    below = set(under(r, viewer))
    if not whole and not below & set(members):
        raise Forbidden(department_id)
    return dept, members, plant, whole, below


def may_see_department(r: Any, viewer: str, department_id: str) -> bool:
    """Whether :func:`department` would answer this viewer (brief 386)."""
    try:
        _scope(_cached(r), viewer, department_id, None)
    except Forbidden:
        return False
    return True


def department(r: Any, viewer: str, department_id: str, *, today: date, plant_id: Optional[str] = None) -> dict[str, Any]:
    r = _cached(r)
    dept, members, plant, whole, below = _scope(r, viewer, department_id, plant_id)
    shown = members if whole else [u for u in members if u in below]
    agg = _aggregate(r, members, today)
    kpis = agg.pop("kpis")
    agg.pop("slips")
    projects = [_project_out(r, p, today, [], "department") for p in r.projects_of(members)]
    tickets = [t for t in r.tickets_of(members) if t.status not in CLOSED_TICKET]
    return {"id": department_id, "name": dept.name, "plant_id": plant, "whole": whole, **agg, "kpis": kpis,
            "people_count": agg["people"],
            "department_goals": [{"id": str(g.id), "title": goal_title(r, g), "status": g.status, "due": _iso(g.due)}
                                 for g in r.department_goals(department_id, viewer)],
            "people": [_person_row(r, u, today) for u in _by_name(r, shown)],  # only those the viewer may see
            "projects": sorted(projects, key=lambda x: (x["title"].lower(), x["id"])),
            "open_work": {"open": len(tickets), "overdue": sum(overdue(t, today) for t in tickets),
                          "waiting": sum(t.status == "waiting" for t in tickets)}}


def may_see_plant(r: Any, viewer: str, plant_id: str) -> bool:
    """Whether :func:`plant` would answer this viewer (brief 386: a page does not ask what would be refused)."""
    return _leads(_cached(r), viewer, plant_id)


def plant(r: Any, viewer: str, plant_id: str, *, today: date) -> dict[str, Any]:
    """All departments of one plant side by side. Departments only: no people in this view."""
    r = _cached(r)
    if not _leads(r, viewer, plant_id):
        raise Forbidden(plant_id)
    here = [u for u in _members(r) if _position(r, u)[0] == plant_id]
    departments = []
    for dept, people in _group(r, here):
        agg = _aggregate(r, people, today)
        departments.append({"id": str(dept.id), "name": dept.name, **agg, "slips": len(agg["slips"])})
    return {"plant_id": plant_id, "departments": departments}


# ---- 1:1 prep ----------------------------------------------------------------------------------------------------

def _value_at(series: list[Any], day: date) -> Optional[float]:
    before = [v for v in series if _day(v.period_start) <= day and v.value is not None]
    return float(max(before, key=lambda v: _day(v.period_start)).value) if before else None


def prep(r: Any, viewer: str, person: str, *, since: Optional[date], today: date) -> dict[str, Any]:
    r = _cached(r)
    if not can_open(r, viewer, person):
        raise NotVisible(person)
    start = since or today - timedelta(days=DEFAULT_SINCE_DAYS)
    projects = {str(p.id): p for p in r.projects_of([person])}
    tickets = r.tickets_of([person])
    goals, stuck, changes = [], [], []

    def change(on: Any, text: str, href: str) -> None:
        changes.append({"on": _iso(on), "text": text, "href": href})

    for g in r.goals_for(person):
        title = goal_title(r, g, projects)
        log = _newest_first(r.checkins(g.id))
        goals.append({"id": str(g.id), "title": title, "status": g.status, "due": _iso(g.due),
                      "checkins": [{"on": _iso(_checkin_day(c)), "status": c.status, "note": c.note or ""}
                                   for c in log[:4]]})
        if g.status in ("at_risk", "off_track"):
            stuck.append({"kind": "goal", "reason": f"Goal {title} is {g.status.replace('_', ' ')}", "href": "#goals"})
        for c in log:
            if (_checkin_day(c) or date.min) >= start:
                change(_checkin_day(c), f"Check-in on {title}: {c.status.replace('_', ' ')}. {c.note or ''}".strip(),
                       "#goals")

    for v in r.kpis_for(person):
        d = r.kpi_def(v.kpi_key)
        series = r.kpi_series(v.kpi_key, v.owner_kind, v.owner_id, weeks=max(4, (today - start).days // 7 + 2))
        before, now = _value_at(series, start), _value_at(series, today)
        if before is not None and now is not None and before != now:
            change(today, f"{d.name if d else v.kpi_key} went from {_num(before)} to {_num(now)}", "/me/scorecard")

    for pid, p in projects.items():
        why = project_health(p, today)[2]
        if why:
            stuck.append({"kind": "project", "reason": f"Project {p.title}: {why}", "href": f"/projects/{pid}"})
        if p.health_at is not None and _day(p.health_at) >= start:
            change(p.health_at, f"Project {p.title} posted {p.health.replace('_', ' ')}", f"/projects/{pid}")

    for t in tickets:
        href = f"/tickets/{t.id}"
        if overdue(t, today):
            stuck.append({"kind": "ticket", "reason": f"Ticket #{t.number} {t.title}: overdue since {_iso(t.due_on)}",
                          "href": href})
        elif t.status == "waiting":
            stuck.append({"kind": "ticket", "reason": f"Ticket #{t.number} {t.title}: waiting for {t.wait_reason}",
                          "href": href})
        if t.status in CLOSED_TICKET and _day(t.updated_at) >= start:
            change(t.updated_at, f"Ticket #{t.number} {t.title} is {t.status}", href)

    finished = [p for p in projects.values() if p.completed_on is not None and _day(p.completed_on) >= start
                and p.result_label == "improved"]
    wins = {
        "minutes_per_day": round(sum(p.minutes_per_day or 0 for p in finished), 1),
        "value_per_year": round(sum(p.value_per_year or 0 for p in finished), 2),
        "projects": [{"id": str(p.id), "title": p.title} for p in finished],
        "verified_tickets": [{"id": str(t.id), "title": t.title} for t in tickets
                             if t.status == "verified" and _day(t.updated_at) >= start],
    }
    plant_id, level, title = _position(r, person)
    dept = r.department_of(person)
    return {"user_id": person, "name": r.name_of(person), "title": title, "level": level,
            "department": dept.name if dept else None, "since": start.isoformat(), "goals": goals, "wins": wins,
            "stuck": stuck, "changes": sorted(changes, key=lambda c: (c["on"] or "", c["text"]), reverse=True)}


# ---- weekly note -------------------------------------------------------------------------------------------------

def weekly_note(r: Any, viewer: str, *, today: date, app_url: str) -> Optional[tuple[str, str]]:
    """(subject, body) for the manager's subtree, or None when nobody is under them. In name order."""
    r = _cached(r)
    people = _by_name(r, under(r, viewer))
    if not people:
        return None
    week = today - timedelta(days=7)
    moved, at_risk, missing, off = [], [], [], 0
    for u in people:
        name, goals = r.name_of(u), r.goals_for(u)
        log = _log(r, goals)
        for g in goals:
            title = goal_title(r, g)
            off += g.status == "off_track"
            if g.status in ("at_risk", "off_track"):
                at_risk.append(f"{name}: {title} is {g.status.replace('_', ' ')}")
            recent = [c for c in _newest_first(log[str(g.id)]) if (_checkin_day(c) or date.min) >= week]
            if recent:
                c = recent[0]
                moved.append(f"{name}: {title}, {c.status.replace('_', ' ')}. {c.note or ''}".strip())
        if (why := checkin_slip(goals, log, today)):
            missing.append(f"{name}: {why}")
    projects = [f"{p.title} ({r.name_of(str(p.owner_id))})" for p in r.projects_of(people)
                if p.status in OPEN_PROJECT and p.health == "off_track" and _day(p.health_at) >= week]
    out = []
    for heading, lines in (("What moved", moved), ("Goals at risk", at_risk),
                           ("Projects that went off track", sorted(projects)), ("Missing check-ins", missing)):
        out += [heading, *([f"  {x}" for x in lines] or ["  Nothing."]), ""]
    out.append(f"Open my team: {app_url.rstrip('/')}/team")
    subject = f"Your team this week: {off} goal{'' if off == 1 else 's'} off track, {len(missing)} missing check-in(s)"
    return subject, "\n".join(out)
