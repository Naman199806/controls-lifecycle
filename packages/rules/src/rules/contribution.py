"""The contribution record (brief 229): facts Racklore already holds about one person, each linked to its source.

What this module does NOT do, on purpose: no composite score, no ranking, no top or bottom list, no comparison between
people, nothing about attendance, hours, clicks or activity, and no AI. Every sentence is a fixed template filled with
numbers that are counted or summed from the listed sources. Line results are never split between people: only a
project the person led counts into their verified totals.

The inputs are plain objects from ``store.contribution``; nothing here reads a database.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable, Optional, Sequence

from . import data_quality as dq
from . import kpi
from . import weekly_review as wr
from .goals import meets

FOOTER = ("Facts from Racklore for discussion. Decisions about people are made by managers and HR, "
          "not by this software.")
MODES = ("off", "direct_reports", "chain")     # "off" until an admin turns it on
SORTS = ("name", "department")                 # the only orders a list of people may ever have
TEAM_PARAMS = frozenset({"period", "scope", "sort", "format"})
MAX_TEAM = 100
FIX_LEVEL = 3                                  # the skills matrix's "can do it alone" (rules.sop)
BASELINE_DAYS = 90
MAX_LINES = 4

TICKET_KINDS = {
    "work_order": "Work orders", "quality_hold": "Quality holds", "rework": "Rework",
    "controls_check": "Controls checks", "follow_up": "Follow-ups", "improvement": "Improvements",
}


class SortNotAllowed(ValueError):
    pass


class BadPeriod(ValueError):
    pass


@dataclass(frozen=True)
class Period:
    key: str
    label: str
    start: date
    end: date          # last day, inclusive

    def has(self, d: Optional[date]) -> bool:
        return d is not None and self.start <= d <= self.end


def parse_period(key: Optional[str], today: date) -> Period:
    """``2026-Q4`` or ``2026``; the current quarter when none is given."""
    key = key or f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    m = re.fullmatch(r"(20\d\d)(?:-Q([1-4]))?", key)
    if not m:
        raise BadPeriod("A period is a year (2026) or a quarter (2026-Q4).")
    year, q = int(m.group(1)), m.group(2)
    if q is None:
        return Period(key, str(year), date(year, 1, 1), date(year, 12, 31))
    first = date(year, 3 * int(q) - 2, 1)
    after = date(year + 1, 1, 1) if q == "4" else date(year, 3 * int(q) + 1, 1)
    return Period(key, f"Q{q} {year}", first, after - timedelta(days=1))


# ---- who may see whom ---------------------------------------------------------------------------------------

def may_view(mode: str, viewer: str, person: str, *, can_see: bool, is_admin: bool, in_chain: bool,
             is_direct: bool) -> bool:
    """The person, their chain above and admins, and never more than ``can_see`` allows. In ``direct_reports`` mode
    only the person and their own manager."""
    if mode == "off" or not can_see:
        return False
    if viewer == person:
        return True
    if mode == "direct_reports":
        return is_direct
    return in_chain or is_admin


def check_team_params(params: Iterable[str], sort: str) -> str:
    """A list of people is in name or department order. Anything that looks like ordering by a number is refused."""
    extra = sorted(set(params) - TEAM_PARAMS)
    if extra or sort not in SORTS:
        raise SortNotAllowed("People are listed by name or by department only. Racklore does not rank people.")
    return sort


def order_people(people: Sequence[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    def key(p: dict[str, Any]) -> tuple:
        name = (p["name"].casefold(), p["id"])
        return ((p.get("department") or "~").casefold(), *name) if sort == "department" else name

    return sorted(people, key=key)


# ---- wording (templates only) ---------------------------------------------------------------------------------

def _n(v: float) -> str:
    return f"{int(round(v)):,}" if abs(v - round(v)) < 0.05 else f"{v:,.1f}"


def _s(n: float, word: str) -> str:
    return f"{_n(n)} {word}{'' if n == 1 else 's'}"


def _pct(v: Optional[float]) -> str:
    return "no data yet" if v is None else f"{v * 100:.0f}%"


def source(label: str, href: str, detail: str = "", on: Optional[date] = None) -> dict[str, Any]:
    return {"label": label, "href": href, "detail": detail, "on": on.isoformat() if on else None}


def _metric(key: str, group: str, label: str, value: Optional[float], display: str, sentence: str,
            sources: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {"key": key, "group": group, "label": label, "value": value, "display": display, "sentence": sentence,
            "context": "", "sources": list(sources)}


def _count(key: str, group: str, label: str, sentence: str, sources: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """A number that is simply how many sources it has."""
    n = len(sources)
    return _metric(key, group, label, n, str(n), sentence.format(n=n), sources)


def _project_href(p: Any) -> str:
    return f"/projects/{p.id}"


def _ticket(t: Any, detail: str = "", on: Optional[date] = None) -> dict[str, Any]:
    return source(f"#{t.number} {t.title}", f"/tickets/{t.id}", detail, on)


# ---- verified wins --------------------------------------------------------------------------------------------

def _outcome_text(minutes: Optional[float], savings: Optional[float]) -> str:
    if minutes is None:
        return "no verified result yet"
    out = f"{_n(minutes)} min a month recovered"
    return out if savings is None else f"{out}, ${_n(savings)} a month saved"


def _wins(f: Any, period: Period) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[date, str]]]:
    """(metrics, top verified wins, (date, title) of every verified win for the chart over time)."""
    finished = [p for p in f.projects if p.status == "done" and period.has(p.completed_on)]
    proved = [p for p in finished if p.minutes_per_month is not None and p.minutes_per_month > 0]
    led = [p for p in finished if p.led]
    helped = [p for p in finished if not p.led]
    proved_led = [p for p in proved if p.led]
    minutes = sum(p.minutes_per_month for p in proved_led)
    priced = [p for p in proved_led if p.savings_per_month is not None]
    savings = sum(p.savings_per_month for p in priced)

    def src(p: Any) -> dict[str, Any]:
        return source(p.title, _project_href(p), _outcome_text(p.minutes_per_month, p.savings_per_month),
                      p.completed_on)

    ideas = [source(i.title, f"/tickets/{i.ticket_id}", "idea that became a project", i.on)
             for i in f.ideas if period.has(i.on)]
    fixes = [source(x.title, f"/incidents/{x.incident_id}", "confirmed fix", x.on) for x in f.fixes if period.has(x.on)]
    repeats = [source(p.title, _project_href(p), f"{p.repeat_before} repeat stops before, 0 after", p.completed_on)
               for p in proved_led if p.repeat_before > 0 and p.repeat_after == 0]

    metrics = [
        _metric("verified_minutes", "wins", "Verified minutes recovered", minutes, _n(minutes),
                f"{_n(minutes)} minutes a month recovered, from {_s(len(proved_led), 'project')} they led.",
                [src(p) for p in proved_led]),
        _metric("verified_savings", "wins", "Verified savings", savings if priced else None,
                f"${_n(savings)}" if priced else "no data yet",
                f"${_n(savings)} a month saved, from {_s(len(priced), 'project')} with the plant's own cost."
                if priced else "No verified savings: no finished project had the plant's own cost on it.",
                [src(p) for p in priced]),
        _count("projects_led", "wins", "Projects finished as lead", "Led {n} finished project(s).",
               [src(p) for p in led]),
        _count("projects_helped", "wins", "Projects helped on",
               "Worked on tickets in {n} finished project(s) led by someone else. Their results are not added to "
               "the totals above.", [src(p) for p in helped]),
        _count("ideas_to_projects", "wins", "Ideas that became projects", "{n} idea(s) became a project.", ideas),
        _count("fixes_captured", "wins", "Fixes captured", "Confirmed {n} fix(es) for the next person.", fixes),
        _count("repeat_faults_eliminated", "wins", "Repeat faults eliminated",
               "{n} project(s) they led ended repeat stops on the same fault.", repeats),
    ]
    top = [{"title": p.title, "href": _project_href(p), "role": "led" if p.led else "helped",
            "on": p.completed_on.isoformat(), "minutes_per_month": p.minutes_per_month,
            "savings_per_month": p.savings_per_month}
           for p in sorted(proved, key=lambda p: (not p.led, -p.minutes_per_month, p.title))[:5]]
    return metrics, top, [(p.completed_on, p.title) for p in proved]


# ---- goals ----------------------------------------------------------------------------------------------------

_STATE = {"met": "met", "missed": "missed", "open": "open", "no_data": "no data yet"}


def _goal_state(g: Any, today: date) -> str:
    if g.due >= today:
        return "open"
    if g.value is None:
        return "no_data"
    return "met" if meets(g.value, g.target, g.direction) else "missed"


def _check_slots(g: Any, period: Period, today: date) -> set[date]:
    """The weeks or months a check-in was due for, inside the period and up to today."""
    d = max(g.start_on, period.start)
    last = min(g.due, period.end, today)
    out: set[date] = set()
    while d <= last:
        out.add(_slot(d, g.cadence))
        d += timedelta(days=1)
    return out


def _slot(d: date, cadence: str) -> date:
    return d.replace(day=1) if cadence == "monthly" else d - timedelta(days=d.weekday())


def _goals(f: Any, period: Period, today: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    goals = []
    due_slots = kept = 0
    for g in sorted(f.goals, key=lambda g: (g.due, g.title)):
        if g.agreement != "accepted" or g.start_on > period.end or g.due < period.start:
            continue
        slots = _check_slots(g, period, today)
        done = len(slots & {_slot(d, g.cadence) for d in g.checkins})
        due_slots, kept = due_slots + len(slots), kept + done
        goals.append({"id": g.id, "title": g.title, "state": _goal_state(g, today), "due": g.due.isoformat(),
                      "href": "/goals", "checkins_kept": done, "checkins_due": len(slots)})

    def src(state: Optional[str]) -> list[dict[str, Any]]:
        return [source(g["title"], g["href"], _STATE[g["state"]], date.fromisoformat(g["due"]))
                for g in goals if state is None or g["state"] == state]

    metrics = [
        _count("goals_agreed", "goals", "Goals agreed", "{n} goal(s) agreed for this period.", src(None)),
        _count("goals_met", "goals", "Goals met", "{n} goal(s) met by their due date.", src("met")),
        _count("goals_missed", "goals", "Goals missed", "{n} goal(s) past due and not met.", src("missed")),
        _count("goals_open", "goals", "Goals open", "{n} goal(s) still open.", src("open")),
        _metric("checkins_kept", "goals", "Check-ins kept", kept, f"{kept} of {due_slots}",
                f"{kept} of {_s(due_slots, 'check-in')} written.",
                [source(g["title"], g["href"], f"{g['checkins_kept']} of {g['checkins_due']}")
                 for g in goals if g["checkins_due"]]),
    ]
    if any(g["state"] == "no_data" for g in goals):
        metrics.insert(4, _count("goals_no_data", "goals", "Goals with no data",
                                 "{n} goal(s) past due with no number to judge them by.", src("no_data")))
    return metrics, goals


# ---- work done ------------------------------------------------------------------------------------------------

def _closed(t: Any) -> bool:
    return t.status in ("done", "verified")


def _work(f: Any, period: Period, department: Optional[str]) -> list[dict[str, Any]]:
    done = [t for t in f.tickets if _closed(t) and period.has(t.closed_on) and t.close_reason != "duplicate"]
    metrics = []
    for kind, label in TICKET_KINDS.items():
        mine = [t for t in done if t.kind == kind]
        if mine:
            metrics.append(_count(f"tickets_{kind}", "work", f"{label} closed", "Closed {n} of them.",
                                  [_ticket(t, "closed", t.closed_on) for t in mine]))
    due = [t for t in f.tickets if "pm" in {str(x).casefold() for x in t.labels} and period.has(t.due_on)
           and (_closed(t) or t.due_on < f.today)]
    if due or department == "maintenance":
        on_time = [t for t in due if _closed(t) and t.closed_on <= t.due_on]
        metrics.append(_metric(
            "pm_on_time", "work", "PMs done on time", len(on_time), f"{len(on_time)} of {len(due)}",
            f"{len(on_time)} of {_s(len(due), 'PM job')} due in the period were closed on or before the due date.",
            [_ticket(t, "on time" if t in on_time else "late or open", t.due_on) for t in due]))
    changes = [source(c.title, c.href, c.role, c.on) for c in f.eng_changes if period.has(c.on)]
    if changes or department in ("process_engineering", "controls"):
        metrics.append(_count("eng_changes", "work", "Engineering changes", "Raised or checked {n} change(s).", changes))
    ppap = [source(x.title, f"/tickets/{x.ticket_id}", x.status.replace("_", " "), x.on)
            for x in f.ppap if period.has(x.on)]
    if ppap or department == "npi":
        metrics.append(_count("ppap_items", "work", "PPAP items", "{n} PPAP item(s) they owned.", ppap))
    holds = [_ticket(t, "closed", t.closed_on) for t in done if t.kind == "quality_hold"]
    if holds or department == "quality":
        metrics.append(_count("holds_handled", "work", "Holds handled", "Closed {n} quality hold(s).", holds))
    return metrics


# ---- skills and coverage --------------------------------------------------------------------------------------

def _skills(f: Any) -> list[dict[str, Any]]:
    """As of today, not the period: what they are signed off on, and where nobody else on their shift can."""
    signed = [source(f"{c.skill} ({c.line})", f"/lines/{c.line_id}/skills", "signed off", c.confirmed_on)
              for c in f.crew if c.mine and c.level >= FIX_LEVEL and c.confirmed_on]
    able: dict[tuple[str, str, str], set[str]] = {}
    for c in f.crew:
        if c.level >= FIX_LEVEL:
            able.setdefault((c.line_id, c.skill_key, c.shift), set()).add(c.person_key)
    only = [source(f"{c.skill} ({c.line})", f"/lines/{c.line_id}/skills",
                   f"only cover{f' on the {c.shift} shift' if c.shift else ''}")
            for c in f.crew if c.mine and able.get((c.line_id, c.skill_key, c.shift)) == {c.person_key}]
    return [
        _count("skills_signed_off", "skills", "Skills signed off", "Signed off on {n} skill(s), as of today.", signed),
        _count("only_cover", "skills", "Only cover", "{n} skill(s) that nobody else on their shift can do alone.", only),
    ]


# ---- context ---------------------------------------------------------------------------------------------------

def _line_figures(periods: Sequence[Any], stops: Sequence[Any]) -> tuple[Optional[float], Optional[float]]:
    """(OEE, unplanned stops per 8 planned hours), or no data."""
    if not periods:
        return None, None
    got = kpi.oee(periods, stops)
    hours = got.inputs.planned_production_minutes / 60
    if not hours:
        return got.oee, None
    lines = {p.line_id for p in periods}
    a, b = min(p.start for p in periods), max(p.end for p in periods)
    n = sum(1 for s in stops if not s.planned and s.line_id in lines and a <= s.start < b)
    return got.oee, n / hours * 8


def _at(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def primary_lines(f: Any) -> list[str]:
    own = list(f.owned_line_ids) or sorted({c.line_id for c in f.crew if c.mine})
    worked = sorted({t.line_id for t in f.tickets if t.line_id})
    return [x for x in (own or worked) if x in f.lines][:MAX_LINES]


def _trust(f: Any, line_id: str) -> str:
    q = f.quality.get(line_id)
    if q is None or not q.inputs.connection_ids:
        return "no live data"
    got = dq.assess_inputs(q.inputs, start=q.start, end=q.end, now=q.now)
    return "needs checking" if any(t.status == "check" for t in got.kpis.values()) else "ok"


def _context(f: Any, period: Period) -> tuple[dict[str, Any], list[Any], list[Any], list[str]]:
    periods, stops = wr.periods_from(f.runs), wr.stops_from(f.stops)
    since = _at(period.start - timedelta(days=BASELINE_DAYS))
    until = _at(period.start)
    base = [p for p in periods if since <= p.start < until]
    window = f"the {BASELINE_DAYS} days before this period"
    if not base:                       # a plant that started feeding data inside the period: say which window is used
        base, window = [p for p in periods if until <= p.start < _at(period.end + timedelta(days=1))], "this period"
    mine = primary_lines(f)
    lines = []
    for lid in mine:
        plant_lines = {k for k, v in f.lines.items() if v.plant_id == f.lines[lid].plant_id}
        oee, rate = _line_figures([p for p in base if p.line_id == lid], stops)
        poee, prate = _line_figures([p for p in base if p.line_id in plant_lines], stops)
        trust = _trust(f, lid)
        stop_text = ("no data yet" if rate is None or prate is None
                     else f"{rate:.1f} stops per 8 h (plant {prate:.1f})")
        lines.append({"id": lid, "name": f.lines[lid].name, "href": f"/lines/{lid}", "trust": trust,
                      "baseline_oee": oee, "plant_oee": poee, "stop_rate": rate, "plant_stop_rate": prate,
                      "window": window,
                      "sentence": f"{f.lines[lid].name}: OEE {_pct(oee)} (plant {_pct(poee)}) and {stop_text} over "
                                  f"{window}. Data trust: {trust}."})
    open_tickets = [t for t in f.tickets if not _closed(t)]
    open_projects = [p for p in f.projects if p.status in ("planned", "in_progress")]
    open_goals = [g for g in f.goals if g.agreement == "accepted" and g.due >= f.today]
    workload = {"open_items": len(open_tickets) + len(open_projects) + len(open_goals),
                "open_tickets": len(open_tickets), "open_projects": len(open_projects),
                "open_goals": len(open_goals), "lines_owned": len(f.owned_line_ids)}
    workload["sentence"] = (f"Open now: {_s(len(open_tickets), 'ticket')}, {_s(len(open_projects), 'project')}, "
                            f"{_s(len(open_goals), 'goal')}. Lines owned: {workload['lines_owned']}.")
    return {"workload": workload, "lines": lines}, periods, stops, mine


# ---- charts ----------------------------------------------------------------------------------------------------

def _buckets(period: Period) -> list[tuple[str, date, date]]:
    """Weeks for a quarter, months for a year: (label, first day, day after)."""
    out = []
    d = period.start
    while d <= period.end:
        if (period.end - period.start).days > 100:
            nxt = date(d.year + d.month // 12, d.month % 12 + 1, 1)
            label = d.strftime("%b")
        else:
            nxt = d + timedelta(days=7)
            label = f"{d:%b} {d.day}"
        out.append((label, d, min(nxt, period.end + timedelta(days=1))))
        d = nxt
    return out


def _months(period: Period) -> list[date]:
    n = 12 if (period.end - period.start).days > 100 else 3
    return [date(period.start.year, period.start.month + i, 1) for i in range(n)]


def _charts(period: Period, wins: Sequence[tuple[date, str]], goals: Sequence[dict[str, Any]],
            metrics: Sequence[dict[str, Any]], f: Any, periods: Sequence[Any], stops: Sequence[Any],
            mine: Sequence[str]) -> dict[str, Any]:
    plants = {f.lines[x].plant_id for x in mine}
    plant_lines = {k for k, v in f.lines.items() if v.plant_id in plants}
    trend = []
    for label, a, b in _buckets(period):
        inside = [p for p in periods if _at(a) <= p.start < _at(b)]
        own, _ = _line_figures([p for p in inside if p.line_id in mine], stops)
        plant, _ = _line_figures([p for p in inside if p.line_id in plant_lines], stops)
        trend.append({"label": label, "lines": own, "plant": plant})
    return {
        "wins_over_time": [{"label": m.strftime("%b"),
                            "value": sum(1 for d, _ in wins if (d.year, d.month) == (m.year, m.month))}
                           for m in _months(period)],
        "goals_status": [{"label": label.capitalize(), "value": sum(1 for g in goals if g["state"] == state)}
                         for state, label in _STATE.items()],
        "work_by_kind": [{"label": m["label"].removesuffix(" closed"), "value": m["value"]} for m in metrics
                         if m["group"] == "work" and m["key"] != "holds_handled" and m["value"]],
        "line_trend": trend,
    }


# ---- the record ------------------------------------------------------------------------------------------------

def build(person: dict[str, Any], f: Any, period: Period) -> dict[str, Any]:
    """The record one person, their managers and admins all see. It does not depend on who is asking."""
    wins, top, dated = _wins(f, period)
    goal_metrics, goals = _goals(f, period, f.today)
    metrics = wins + goal_metrics + _work(f, period, person.get("department_key")) + _skills(f)
    context, periods, stops, mine = _context(f, period)
    beside = " ".join([context["workload"]["sentence"], *(line["sentence"] for line in context["lines"])])
    for m in metrics:
        m["context"] = beside
    return {
        "person": person,
        "period": {"key": period.key, "label": period.label, "start": period.start.isoformat(),
                   "end": period.end.isoformat()},
        "metrics": metrics, "top_wins": top, "goals": goals,
        "open_goals": [g for g in goals if g["state"] == "open"],
        "context": context,
        "charts": _charts(period, dated, goals, metrics, f, periods, stops, mine),
        "footer": FOOTER,
    }


__all__ = [
    "BadPeriod", "FIX_LEVEL", "FOOTER", "MAX_TEAM", "MODES", "Period", "SORTS", "SortNotAllowed", "TEAM_PARAMS",
    "build", "check_team_params", "may_view", "order_people", "parse_period", "primary_lines",
]
