"""The Me overview (brief 232): a read-only summary of my own day.

GET /me/summary   what needs me today, my KPIs against goals, my last verified wins, my next 1:1 notes, setup steps left,
                  my sign-offs and development goals

Only the caller's own data: there is no person parameter. Every number comes from the store module that owns it; the
rules here are fixed (no AI). Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["me"])
STOP_DAYS = 7          # untagged stops of the last week, as onboarding (228) counts them
CARDS, WINS = 4, 3
DEVELOPMENT = "development"     # a goal is a development goal when its title starts with this word
CLOSED_TICKETS = ("done", "verified")

# What each department sees first; goals to answer always follow approvals.
ORDER = {
    "production": ("stops", "rounds", "tickets", "pm", "approvals"),
    "maintenance": ("tickets", "pm", "stops", "rounds", "approvals"),
    "quality": ("tickets", "rounds", "approvals", "stops", "pm"),
    "controls": ("approvals", "tickets", "stops", "pm", "rounds"),
    "process_engineering": ("approvals", "tickets", "stops", "rounds", "pm"),
    "continuous_improvement": ("tickets", "stops", "approvals", "rounds", "pm"),
    "npi": ("tickets", "approvals", "stops", "rounds", "pm"),
    "plant_leadership": ("approvals", "tickets", "stops", "pm", "rounds"),
}
ROWS = {
    "stops": ("Stops to tag on my lines", "/floor/stops"),
    "tickets": ("Tickets due", "/tickets"),
    "pm": ("PMs due", "/me?tab=work"),
    "rounds": ("Rounds due", "/floor/rounds"),
    "approvals": ("Line book changes waiting on me", "/book"),
    "goals": ("Goals waiting for my answer", "/me?tab=scorecard"),
}


class MeTodayRow(BaseModel):
    key: str
    label: str
    count: int
    href: str


class MeKpi(BaseModel):
    key: str
    name: str
    unit: str
    value: Optional[float]
    status: Literal["live", "partial", "no_data"]
    feed_hint: str
    target: Optional[float]
    goal_status: Optional[str]


class MeWin(BaseModel):
    title: str
    href: str
    on: date
    minutes_per_month: float


class MeWins(BaseModel):
    off: bool                       # the company turned the contribution record (229) off
    items: list[MeWin]


class MeOneOnOne(BaseModel):
    manager: str
    notes: str
    last_met_at: Optional[datetime]


class MeStep(BaseModel):
    key: str
    label: str


class MeSkill(BaseModel):
    title: str
    line: str
    on: date


class MeDevelopmentGoal(BaseModel):
    title: str
    status: str


class MeSummary(BaseModel):
    department_key: Optional[str]
    today: list[MeTodayRow]
    kpis: list[MeKpi]
    wins: MeWins
    one_on_one: Optional[MeOneOnOne]
    setup: list[MeStep]
    skills: Optional[list[MeSkill]]          # None: I am in no skills matrix
    development_goals: list[MeDevelopmentGoal]


# ---- fixed rules ----------------------------------------------------------------------------------------

def pm_due(task: Any, today: date) -> bool:
    """Due today, overdue or never done (features/machines/pm-due, the calendar part)."""
    if not task.interval_days:
        return False
    return task.last_done_at is None or task.last_done_at.date() + timedelta(days=task.interval_days) <= today


def round_due(a_round: dict[str, Any], now: datetime) -> bool:
    return any(p["start"] <= now <= p["late_until"] and p["finished_at"] is None for p in a_round["periods"])


def _cards(values: list[Any], goals: list[Any]) -> list[dict[str, Any]]:
    from rules.kpi_library import get_def

    latest: dict[str, Any] = {}
    for v in values:                                             # one card per KPI: the one a goal is on wins
        held = any(g.kpi_key == v.kpi_key and str(g.owner_id) == str(v.owner_id) for g in goals)
        if v.kpi_key not in latest or held:
            latest[v.kpi_key] = v
    cards = []
    for v in latest.values():
        mine = [g for g in goals if g.kpi_key == v.kpi_key]
        goal = next((g for g in mine if str(g.owner_id) == str(v.owner_id)), mine[0] if mine else None)
        d = get_def(v.kpi_key)
        cards.append({"key": v.kpi_key, "name": d.name if d else v.kpi_key.replace("_", " "),
                      "unit": d.unit if d else "", "value": v.value, "status": v.status, "feed_hint": v.feed_hint,
                      "target": goal.target if goal else None, "goal_status": goal.status if goal else None})
    return sorted(cards, key=lambda c: c["target"] is None)[:CARDS]


def build_summary(src: Any, today: date) -> dict[str, Any]:
    dept = src.department()
    counts = {"stops": src.stops(), "tickets": src.tickets(), "pm": src.pms(), "rounds": src.rounds(),
              "approvals": src.approvals(), "goals": src.goals_to_answer()}
    order = list(ORDER.get(dept, ("stops", "tickets", "pm", "rounds", "approvals")))
    order.insert(order.index("approvals") + 1, "goals")
    goals, wins = src.goals(), src.wins()
    return {
        "department_key": dept,
        "today": [{"key": k, "label": ROWS[k][0], "href": ROWS[k][1], "count": counts[k]} for k in order],
        "kpis": _cards(src.kpis(), goals),
        "wins": {"off": wins is None, "items": sorted(wins or [], key=lambda w: w["on"], reverse=True)[:WINS]},
        "one_on_one": src.one_on_one(),
        "setup": src.setup(),
        "skills": src.skills(),
        "development_goals": [{"title": g.title, "status": g.status} for g in goals
                              if g.title.strip().lower().startswith(DEVELOPMENT)],
    }


# ---- Postgres, through the store ------------------------------------------------------------------------

class SqlSource:
    """One tenant session: everything is asked about the signed-in person only."""

    def __init__(self, s: Any, now: datetime):
        from store import org, personas

        self.s, self.now, self.me = s, now, str(s.user_id)
        self.org = org.load(s)
        owned = self.org.owned_by(self.me)
        self.lines = sorted({o.target_id for o in owned if o.kind == "line"}
                            | {str(a.line_id) for a in personas.lines_for(s)})
        self.machines = sorted(o.target_id for o in owned if o.kind == "machine")
        self._plants: Optional[dict[str, Any]] = None

    def _line_rows(self) -> dict[str, Any]:
        """My lines that still exist (an ownership can outlive its line)."""
        if self._plants is None:
            from store import StoreNotFound, lines

            self._plants = {}
            for i in self.lines:
                try:
                    self._plants[i] = lines.get(self.s, UUID(i))
                except StoreNotFound:
                    pass
        return self._plants

    def department(self) -> Optional[str]:
        d = self.org.department_of(self.me)
        return d.key if d else None

    def stops(self) -> int:
        from store import person_onboarding as ob

        return ob.untagged_stops(self.s, list(self._line_rows()), self.now - timedelta(days=STOP_DAYS))

    def tickets(self) -> int:
        from store import manager_views

        today = self.now.date()
        return sum(1 for t in manager_views.tickets_of(self.s, [self.me])
                   if t.status not in CLOSED_TICKETS and t.due_on is not None and t.due_on <= today)

    def pms(self) -> int:
        from store import StoreNotFound, pm_plans

        due: set[Any] = set()
        for where in [{"line_id": UUID(i)} for i in self._line_rows()] + [{"machine_id": UUID(i)} for i in self.machines]:
            try:
                page = pm_plans.list_tasks(self.s, status="active", limit=200, **where)
            except StoreNotFound:
                continue
            due.update(t.id for t in page.items if pm_due(t, self.now.date()))
        return len(due)

    def rounds(self) -> int:
        from store import rounds

        due = set()
        for line_id, line in self._line_rows().items():
            got = rounds.list_rounds(self.s, line.plant_id, line_id=UUID(line_id), now=self.now)
            due.update(r["section_id"] for r in got["rounds"] if round_due(r, self.now))
        return len(due)

    def approvals(self) -> int:
        from store import line_book

        waiting = {a["change_id"] or a["id"] for a in line_book.my_acks(self.s)}
        for plant_id in {line.plant_id for line in self._line_rows().values()}:
            waiting.update(c["id"] for c in line_book.list_changes(self.s, plant_id, status="in_review",
                                                                   waiting_for_me=True))
        return len(waiting)

    def goals_to_answer(self) -> int:
        from store import person_onboarding as ob

        return len(ob.goals_to_answer(self.s))

    def goals(self) -> list[Any]:
        from store import goals

        repo = goals.SqlRepo(self.s)
        closed = {p.id for p in repo.periods() if p.closed_at}
        return [g for g in repo.goals() if str(g.person_id) == self.me and g.period_id not in closed]

    def kpis(self) -> list[Any]:
        from store import kpi_values

        return kpi_values.kpis_for(self.s, self.me)

    def wins(self) -> Optional[list[dict[str, Any]]]:
        """229's verified wins of this quarter and the last; None when the company turned the record off."""
        from rules import contribution as R

        from .contribution import SqlSource as Records
        from .contribution import _Plant, _record

        src = Records(self.s)
        if src.mode() == "off":
            return None
        current = R.parse_period(None, self.now.date())
        found: dict[str, dict[str, Any]] = {}
        for period in (current, R.parse_period(None, current.start - timedelta(days=1))):
            found.update({w["href"]: w for w in _record(_Plant(src, period), self.me)["top_wins"]})
        return list(found.values())

    def one_on_one(self) -> Optional[dict[str, Any]]:
        from store import manager_views

        boss = self.org.manager_of(self.me)
        if not boss:
            return None
        note = manager_views.get_one_on_one(self.s, boss, self.me)
        person = self.org.people.get(boss)
        return {"manager": (person and person.name) or "My manager", "notes": note.notes,
                "last_met_at": note.last_met_at}

    def setup(self) -> list[dict[str, str]]:
        """228's steps not done yet. Unlike /me/onboarding this records no sign-in."""
        from store import person_onboarding as ob

        if self.org.position_of(self.me) is None:
            return []
        rec = ob.record(self.s, self.me) or {}
        waiting, answered = len(ob.goals_to_answer(self.s)), ob.goals_answered(self.s)
        done = ["sign_in"] + [step for step, column in (("patch", "confirmed_at"), ("action", "step3_done_at"),
                                                        ("numbers", "numbers_seen_at")) if rec.get(column)]
        if answered and not waiting:
            done.append("goals")
        steps = ob.steps_for(self.department(), goals_waiting=waiting, goals_answered=answered)
        return [{"key": x["key"], "label": x["label"]} for x in ob.flow(steps, done, rec.get("skipped") or [])
                if x["status"] != "done"]

    def skills(self) -> Optional[list[dict[str, Any]]]:
        from store import sops

        found, listed = [], False
        for line_id, line in self._line_rows().items():
            mine = {p.id for p in sops.list_people(self.s, UUID(line_id)) if str(p.user_id) == self.me}
            if not mine:
                continue
            listed = True
            found += [{"title": x.sop_title, "line": line.name, "on": x.signed_at.date()}
                      for x in sops.signoffs_for_line(self.s, UUID(line_id)) if x.person_id in mine]
        return found if listed else None


@contextmanager
def _sql_source(principal: Any, now: datetime) -> Iterator[Any]:
    with tenant_db(principal) as s:
        yield SqlSource(s, now)


def get_source_factory() -> Any:
    return _sql_source


@router.get("/me/summary", response_model=MeSummary)
def my_summary(principal=Depends(require("plant:read")), factory=Depends(get_source_factory)) -> MeSummary:
    if principal.kind != "user" or principal.user_id is None:
        raise HTTPException(403, "This page is for signed-in people.")
    now = datetime.now(timezone.utc)
    with factory(principal, now) as src:
        return MeSummary(**build_summary(src, now.date()))


__all__ = ["SqlSource", "build_summary", "get_source_factory", "router"]
