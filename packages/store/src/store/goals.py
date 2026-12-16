"""Goals that cascade from company to person (brief 225, docs/org-contract.md).

``Goals`` is the contract surface (``goals_for``, ``goals_under``, ``checkins``) plus the writes: propose or set, accept
or send back, check in, close a period, copy forward. It works over a repository (``SqlRepo`` here, ``MemRepo`` in
``store.goals_fake``), so the flow is the same with and without a database.

Collaborators are passed in because other briefs own them and ``store`` may not import ``rules``:

* ``rules``  - the ``rules.goals`` module (status projection, cascade arithmetic, period bounds).
* ``org``    - brief 223: ``can_see``, ``subtree``, ``manager_of``, ``owners_of`` (``department_of`` optional).
* ``values`` - KPI numbers from brief 224: ``series(kpi_key, owner_kind, owner_id) -> [(date, value)]`` and
  ``kpis_for(user_id) -> [dict]``.

Visibility: company, plant and department goals are shared. Team and person goals are seen by the person, the people in
the agreement, admins, anyone whose own goal hangs under them, and whoever ``org.can_see`` allows. Peers (same manager)
only when the company turns that on. Closed periods are read-only. Read-only toward the plant.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields, replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional, Sequence
from uuid import UUID

from parser import AppError

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

OWNER_KINDS = ("company", "plant", "department", "team", "person")
SHARED_KINDS = ("company", "plant", "department")
AGREEMENTS = ("proposed", "accepted", "sent_back")
HEALTH = ("on_track", "at_risk", "off_track")
PERIOD_KINDS = ("quarterly", "yearly")
CADENCES = ("weekly", "monthly")
MAX_GOALS = 2000
MAX_SPLIT = 100
_MATERIAL = ("title", "kpi_key", "project_id", "target", "baseline", "due", "parent_goal_id", "unit")


class GoalForbidden(AppError):
    code = "GOALS_FORBIDDEN"


@dataclass(frozen=True)
class Goal:
    id: UUID
    kpi_key: Optional[str]
    project_id: Optional[UUID]
    owner_kind: str
    owner_id: UUID
    target: float
    baseline: float
    due: date
    parent_goal_id: Optional[UUID]
    status: str                       # on_track | at_risk | off_track | proposed
    title: str
    unit: str
    direction: str
    period_id: UUID
    person_id: UUID                   # the accountable person: writes the check-ins and agrees to the goal
    person_name: str
    owner_name: str
    agreement: str                    # proposed | accepted | sent_back
    awaiting_id: Optional[UUID]       # who must answer (None while proposed: an admin)
    proposed_by: UUID
    cadence: str
    start_on: date
    projected: Optional[float] = None
    has_data: bool = False
    copied_from: Optional[UUID] = None


@dataclass(frozen=True)
class Period:
    id: UUID
    name: str
    starts_on: date
    ends_on: date
    closed_at: Optional[datetime] = None


@dataclass(frozen=True)
class Settings:
    period_kind: str = "quarterly"
    peers_see_goals: bool = False


@dataclass(frozen=True)
class CheckIn:
    id: UUID
    goal_id: UUID
    period_start: date
    health: str
    note: str
    value: Optional[float]
    previous: Optional[float]
    author_id: UUID
    author_name: str
    created_at: datetime


@dataclass(frozen=True)
class Event:
    id: UUID
    goal_id: UUID
    action: str                       # proposed | set | changed | accepted | sent_back | copied
    actor_id: UUID
    actor_name: str
    note: str
    changes: dict[str, Any]
    at: datetime


class NoValues:
    """Stands in until brief 224's values exist: every KPI says "no data"."""

    def series(self, kpi_key: str, owner_kind: str, owner_id: UUID) -> list[tuple[date, float]]:
        return []

    def kpis_for(self, user_id: UUID) -> list[dict[str, Any]]:
        return []


class NoOrg:
    """Stands in until brief 223's org exists: no manager, no reports, so only admins act for others."""

    def can_see(self, viewer_user_id: Any, person_user_id: Any) -> bool:
        return False

    def subtree(self, user_id: Any, direct_only: bool = False) -> list[Any]:
        return []

    def manager_of(self, user_id: Any) -> None:
        return None

    def owners_of(self, kind: str, target_id: Any) -> list[Any]:
        return []


def _bad(name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name})


def _text(name: str, value: Optional[str], lo: int, hi: int) -> str:
    v = (value or "").strip()
    if not lo <= len(v) <= hi:
        raise _bad(name, f"{name} must be {lo} to {hi} characters" if lo else f"{name} must be at most {hi} characters")
    return v


def _number(name: str, value: Any) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise _bad(name, f"{name} must be a number") from None
    if v != v or abs(v) >= 1e12:
        raise _bad(name, f"{name} must be a number")
    return v


def _uid(value: Any) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


class Goals:
    def __init__(self, repo: Any, *, rules: Any, org: Any = None, values: Any = None, actor: Any = None,
                 is_admin: bool = False, today: Optional[date] = None,
                 names: Optional[Callable[[UUID], Optional[str]]] = None) -> None:
        self.repo = repo
        self.rules = rules
        self.org = org or NoOrg()
        self.values = values or NoValues()
        self.actor = _uid(actor) if actor else UUID(int=0)
        self.is_admin = is_admin
        self.today = today or datetime.now(timezone.utc).date()
        self._names = names or (lambda _u: None)

    # ---- contract (docs/org-contract.md) --------------------------------------------------------

    def goals_for(self, user_id: Any) -> list[Goal]:
        uid = _uid(user_id)
        return [g for g in self.repo.goals() if g.person_id == uid]

    def goals_under(self, user_id: Any) -> list[Goal]:
        below = {_uid(u) for u in self.org.subtree(_uid(user_id))} - {_uid(user_id)}
        return [g for g in self.repo.goals() if g.person_id in below]

    def checkins(self, goal_id: Any) -> list[CheckIn]:
        return self.repo.checkins(_uid(goal_id))

    # ---- who may ---------------------------------------------------------------------------------

    def manages(self, person_id: UUID) -> bool:
        if self.is_admin:
            return True
        return person_id != self.actor and person_id in {_uid(u) for u in self.org.subtree(self.actor)}

    def _may_write(self, kind: str, owner_id: UUID, person_id: UUID) -> bool:
        if self.is_admin:
            return True
        if kind in ("company", "plant"):
            return False
        if kind == "department":
            return self.actor in {_uid(u) for u in self.org.owners_of("department", owner_id)}
        return person_id == self.actor or self.manages(person_id)

    def visible_goals(self, period_id: Any = None) -> list[Goal]:
        every = self.repo.goals()
        by_id = {g.id: g for g in every}
        above: set[UUID] = set()
        for g in every:
            if g.person_id == self.actor:
                p = g.parent_goal_id
                while p and p in by_id and p not in above:
                    above.add(p)
                    p = by_id[p].parent_goal_id
        peers_open = self.repo.settings().peers_see_goals
        mine = self.org.manager_of(self.actor)
        seen: dict[UUID, bool] = {}

        def person_visible(person: UUID) -> bool:
            if person not in seen:
                theirs = self.org.manager_of(person)
                if mine and theirs and _uid(mine) == _uid(theirs):
                    seen[person] = peers_open
                else:
                    seen[person] = bool(self.org.can_see(self.actor, person))
            return seen[person]

        want = _uid(period_id) if period_id else None
        return [g for g in every
                if (want is None or g.period_id == want)
                and (self.is_admin or g.owner_kind in SHARED_KINDS or g.id in above
                     or self.actor in (g.person_id, g.awaiting_id, g.proposed_by) or person_visible(g.person_id))]

    def get(self, goal_id: Any) -> Goal:
        gid = _uid(goal_id)
        for g in self.visible_goals():
            if g.id == gid:
                return g
        raise StoreNotFound(f"goal {gid} not found", details={"table": "goal", "id": str(gid)})

    # ---- periods and settings ---------------------------------------------------------------------

    def periods(self) -> list[Period]:
        return sorted(self.repo.periods(), key=lambda p: (p.starts_on, p.name), reverse=True)

    def period(self, period_id: Any) -> Period:
        pid = _uid(period_id)
        for p in self.repo.periods():
            if p.id == pid:
                return p
        raise StoreNotFound(f"period {pid} not found", details={"table": "goal_period", "id": str(pid)})

    def _open(self, period_id: Any) -> Period:
        p = self.period(period_id)
        if p.closed_at:
            raise StoreInvalidTransition(f"{p.name} is closed and read-only.")
        return p

    def ensure_period(self, day: date) -> Period:
        name, start, end = self.rules.period_bounds(self.repo.settings().period_kind, day)
        for p in self.repo.periods():
            if p.name == name:
                return p
        return self.repo.add_period(Period(uuid7(), name, start, end))

    def current_period(self) -> Optional[Period]:
        live = [p for p in self.periods() if p.starts_on <= self.today <= p.ends_on]
        return live[0] if live else (self.periods() or [None])[0]

    def _admin(self) -> None:
        if not self.is_admin:
            raise GoalForbidden("Only a plant admin can do this.")

    def save_settings(self, period_kind: str, peers_see_goals: bool) -> Settings:
        self._admin()
        if period_kind not in PERIOD_KINDS:
            raise _bad("period_kind", "period_kind must be quarterly or yearly")
        return self.repo.save_settings(Settings(period_kind, bool(peers_see_goals)))

    def open_period(self, day: date) -> Period:
        self._admin()
        return self.ensure_period(day)

    def close_period(self, period_id: Any) -> Period:
        self._admin()
        p = self._open(period_id)
        self.refresh([g for g in self.repo.goals() if g.period_id == p.id])   # the frozen statuses
        return self.repo.save_period(replace(p, closed_at=datetime.now(timezone.utc)))

    def copy_forward(self, from_period: Any, to_period: Any) -> list[Goal]:
        """Copy the accepted goals into another open period. Each copy starts from today's value and is agreed again."""
        self._admin()
        src, dst = self.period(from_period), self._open(to_period)
        if src.id == dst.id:
            raise _bad("to_period", "copy into a different period")
        every = self.repo.goals()
        done = {g.copied_from: g.id for g in every if g.period_id == dst.id and g.copied_from}
        todo = [g for g in every if g.period_id == src.id and g.agreement == "accepted" and g.id not in done]
        ids = {g.id: uuid7() for g in todo}
        made: list[Goal] = []
        rank = {k: i for i, k in enumerate(OWNER_KINDS)}
        todo.sort(key=lambda g: (rank[g.owner_kind], str(g.id)))
        while todo:   # parents before children
            ready = [g for g in todo if g.parent_goal_id not in {x.id for x in todo}] or todo[:1]
            for old in ready:
                todo.remove(old)
                agreement, awaiting = self._agreement(old.owner_kind, old.person_id)
                pts = self._points(old)
                new = replace(old, id=ids[old.id], period_id=dst.id, due=dst.ends_on, start_on=dst.starts_on,
                              baseline=pts[-1][1] if pts and old.kpi_key else old.baseline,
                              parent_goal_id=ids.get(old.parent_goal_id) or done.get(old.parent_goal_id),
                              agreement=agreement, awaiting_id=awaiting, proposed_by=self.actor, copied_from=old.id,
                              status="proposed", projected=None, has_data=False)
                new = self.repo.add(self._evaluate(new))
                self._log(new, "copied", f"Copied from {src.name}", {})
                made.append(new)
        return made

    # ---- agreement --------------------------------------------------------------------------------

    def _agreement(self, kind: str, person_id: UUID) -> tuple[str, Optional[UUID]]:
        if kind in ("company", "plant"):
            return "accepted", None
        if person_id != self.actor:
            return "proposed", person_id                      # the manager sets, the person answers
        manager = self.org.manager_of(person_id)
        if manager:
            return "proposed", _uid(manager)                  # the person proposes, the manager answers
        return ("accepted", None) if self.is_admin else ("proposed", None)

    def _name(self, user_id: UUID, fallback: Optional[str] = None) -> str:
        return (self._names(user_id) or (fallback or "").strip() or "Unnamed")[:120]

    def _log(self, g: Goal, action: str, note: str, changes: dict[str, Any]) -> None:
        self.repo.add_event(Event(uuid7(), g.id, action, self.actor, self._name(self.actor), note, changes,
                                  datetime.now(timezone.utc)))

    def history(self, goal_id: Any) -> list[Event]:
        return self.repo.events(self.get(goal_id).id)

    def _check_parent(self, g: Goal) -> None:
        if not g.parent_goal_id:
            return
        parent = self.get(g.parent_goal_id)
        if parent.period_id != g.period_id:
            raise _bad("parent_goal_id", "the parent goal is in another period")
        if OWNER_KINDS.index(g.owner_kind) < OWNER_KINDS.index(parent.owner_kind):
            raise _bad("parent_goal_id", "a goal cannot sit under one for a smaller group")
        by_id = {x.id: x for x in self.repo.goals()}
        node: Optional[Goal] = parent
        for _ in range(len(by_id) + 1):
            if node is None:
                return
            if node.id == g.id:
                raise _bad("parent_goal_id", "goals cannot loop")
            node = by_id.get(node.parent_goal_id) if node.parent_goal_id else None

    def _check_measure(self, g: Goal) -> None:
        if not g.kpi_key and not g.project_id:
            raise _bad("kpi_key", "a goal needs a KPI, or a project for a milestone goal")
        if g.project_id and not self.repo.project_exists(g.project_id):
            raise _bad("project_id", "that project does not exist")
        if g.due < g.start_on:
            raise _bad("due", "the date is before the goal starts")

    def create(self, data: dict[str, Any]) -> Goal:
        kind = data.get("owner_kind")
        if kind not in OWNER_KINDS:
            raise _bad("owner_kind", "owner_kind must be company, plant, department, team or person")
        owner_id = _uid(data["owner_id"])
        person = owner_id if kind in ("team", "person") else _uid(data.get("person_id") or self.actor)
        if not self._may_write(kind, owner_id, person):
            raise GoalForbidden("You can set goals for yourself and the people who report to you.")
        if len(self.repo.goals()) >= MAX_GOALS:
            raise _bad("goals", f"at most {MAX_GOALS} goals")
        period = self._open(data["period_id"]) if data.get("period_id") else self.ensure_period(self.today)
        if period.closed_at:
            raise StoreInvalidTransition(f"{period.name} is closed and read-only.")
        cadence = data.get("cadence") or "weekly"
        if cadence not in CADENCES:
            raise _bad("cadence", "cadence must be weekly or monthly")
        kpi = (data.get("kpi_key") or "").strip() or None
        baseline = _number("baseline", data.get("baseline", 0))
        target = _number("target", data.get("target", 1 if not kpi else None))
        agreement, awaiting = self._agreement(kind, person)
        g = Goal(
            id=uuid7(), kpi_key=kpi, project_id=_uid(data["project_id"]) if data.get("project_id") else None,
            owner_kind=kind, owner_id=owner_id, target=target, baseline=baseline,
            due=data.get("due") or period.ends_on,
            parent_goal_id=_uid(data["parent_goal_id"]) if data.get("parent_goal_id") else None,
            status="proposed", title=_text("title", data.get("title"), 1, 200),
            unit=_text("unit", data.get("unit"), 0, 20),
            direction=self.rules.direction_of(baseline, target), period_id=period.id, person_id=person,
            person_name=self._name(person, data.get("person_name")),
            owner_name=_text("owner_name", data.get("owner_name") or data.get("person_name"), 0, 120),
            agreement=agreement, awaiting_id=awaiting, proposed_by=self.actor, cadence=cadence,
            start_on=min(self.today, data.get("due") or period.ends_on) if period.starts_on <= self.today
            else period.starts_on,
        )
        self._check_measure(g)
        self._check_parent(g)
        g = self.repo.add(self._evaluate(g))
        self._log(g, "proposed" if person == self.actor and kind in ("team", "person") else "set",
                  _text("note", data.get("note"), 0, 2000), {"target": g.target, "due": g.due.isoformat()})
        return g

    def split(self, parent_id: Any, parts: Sequence[dict[str, Any]]) -> list[Goal]:
        """A manager splits a goal down: one child per part, each then agreed by its person."""
        if not 1 <= len(parts) <= MAX_SPLIT:
            raise _bad("parts", f"split into 1 to {MAX_SPLIT} goals")
        parent = self.get(parent_id)
        if not self._may_write(parent.owner_kind, parent.owner_id, parent.person_id):
            raise GoalForbidden("Only the goal's owner or their manager can split it.")
        base = {"kpi_key": parent.kpi_key, "project_id": parent.project_id, "title": parent.title,
                "unit": parent.unit, "due": parent.due, "period_id": parent.period_id}
        return [self.create({**base, **{k: v for k, v in p.items() if v is not None}, "parent_goal_id": parent.id})
                for p in parts]

    def edit(self, goal_id: Any, changes: dict[str, Any], note: str = "") -> Goal:
        """Change a goal. Changing what was agreed sends it to the other side again."""
        g = self.get(goal_id)
        self._open(g.period_id)
        if not self._may_write(g.owner_kind, g.owner_id, g.person_id):
            raise GoalForbidden("Only the goal's owner or their manager can change it.")
        clean: dict[str, Any] = {}
        for key, value in changes.items():
            if key in ("target", "baseline"):
                clean[key] = _number(key, value)
            elif key == "title":
                clean[key] = _text("title", value, 1, 200)
            elif key == "unit":
                clean[key] = _text("unit", value, 0, 20)
            elif key == "due" and value:
                clean[key] = value
            elif key in ("project_id", "parent_goal_id"):
                clean[key] = _uid(value) if value else None
            elif key == "kpi_key":
                clean[key] = (value or "").strip() or None
            elif key == "cadence":
                if value not in CADENCES:
                    raise _bad("cadence", "cadence must be weekly or monthly")
                clean[key] = value
        clean = {k: v for k, v in clean.items() if v != getattr(g, k)}
        material = [k for k in clean if k in _MATERIAL]
        if not material and g.agreement != "sent_back":
            return self.repo.save(replace(g, **clean)) if clean else g
        new = replace(g, **clean)
        agreement, awaiting = self._agreement(new.owner_kind, new.person_id)
        new = replace(new, direction=self.rules.direction_of(new.baseline, new.target), agreement=agreement,
                      awaiting_id=awaiting, proposed_by=self.actor)
        self._check_measure(new)
        self._check_parent(new)
        new = self.repo.save(self._evaluate(new))
        self._log(new, "changed", _text("note", note, 0, 2000),
                  {k: [_plain(getattr(g, k)), _plain(getattr(new, k))] for k in material})
        return new

    def respond(self, goal_id: Any, accept: bool, note: str = "") -> Goal:
        g = self.get(goal_id)
        self._open(g.period_id)
        if g.agreement != "proposed":
            raise StoreInvalidTransition("This goal is not waiting for an answer.")
        if not (self.actor == g.awaiting_id or (g.awaiting_id is None and self.is_admin)):
            raise GoalForbidden("Someone else needs to answer this goal.")
        note = _text("note", note, 0 if accept else 1, 2000)
        new = replace(g, agreement="accepted" if accept else "sent_back",
                      awaiting_id=None if accept else g.proposed_by)
        new = self.repo.save(self._evaluate(new))
        self._log(new, "accepted" if accept else "sent_back", note, {})
        return new

    # ---- status, cascade, check-ins ---------------------------------------------------------------

    def _points(self, g: Goal) -> list[tuple[date, float]]:
        if not g.kpi_key:
            return []
        return sorted((d, float(v)) for d, v in self.values.series(g.kpi_key, g.owner_kind, g.owner_id)
                      if v is not None)

    def _evaluate(self, g: Goal) -> Goal:
        if g.kpi_key:
            result = self.rules.project_status(g.baseline, g.target, g.due, self.today, self._points(g), g.direction)
            has_data = result.has_data
        else:
            share = self.repo.project_progress(g.project_id) if g.project_id else None
            result = self.rules.milestone_status(share or 0.0, g.start_on, g.due, self.today)
            has_data = share is not None
        return replace(g, status=result.status if g.agreement == "accepted" else "proposed",
                       projected=result.projected if has_data else None, has_data=has_data)

    def refresh(self, goals: Sequence[Goal]) -> list[Goal]:
        """Recompute statuses (open periods only; closed ones stay as they were) and save what changed."""
        closed = {p.id for p in self.repo.periods() if p.closed_at}
        out = []
        for g in goals:
            new = g if g.period_id in closed else self._evaluate(g)
            out.append(self.repo.save(new) if new != g else g)
        return out

    def cascade(self, goal_id: Any) -> Any:
        parent = self.get(goal_id)
        return self.rules.cascade_check(parent, [g for g in self.repo.goals() if g.parent_goal_id == parent.id])

    def prefill(self, goal_id: Any) -> dict[str, Any]:
        """The KPI movement since the last check-in (or a week ago), so the person only writes why."""
        g = self.get(goal_id)
        since = self.checkins(g.id)
        before_day = self.rules.checkin_period(self.today, g.cadence)
        pts = self._points(g)
        value = pts[-1][1] if pts else None
        older = [c for c in since if c.period_start < before_day and c.value is not None]
        week_ago = [v for d, v in pts if d <= self.today - timedelta(days=7)]
        previous = older[0].value if older else (week_ago[-1] if week_ago else None)
        delta = round(value - previous, 4) if value is not None and previous is not None else None
        unit = f" {g.unit}" if g.unit else ""
        if value is None:
            text = "No data yet for this measure." if g.kpi_key else "Milestone goal: say where it stands."
        elif previous is None:
            text = f"Now at {value:g}{unit}; target {g.target:g}{unit}."
        else:
            text = f"Went from {previous:g} to {value:g}{unit} ({delta:+g}); target {g.target:g}{unit}."
        health = self._evaluate(replace(g, agreement="accepted")).status
        return {"value": value, "previous": previous, "delta": delta, "health": health, "text": text}

    def check_in(self, goal_id: Any, health: str, note: str) -> CheckIn:
        g = self.get(goal_id)
        self._open(g.period_id)
        if self.actor != g.person_id:
            raise GoalForbidden("Only the goal's owner writes its check-ins.")
        if g.agreement != "accepted":
            raise StoreInvalidTransition("Check-ins start once the goal is agreed.")
        if health not in HEALTH:
            raise _bad("health", "health must be on_track, at_risk or off_track")
        pre = self.prefill(g.id)
        return self.repo.put_checkin(CheckIn(
            uuid7(), g.id, self.rules.checkin_period(self.today, g.cadence), health, _text("note", note, 1, 2000),
            pre["value"], pre["previous"], self.actor, self._name(self.actor, g.person_name),
            datetime.now(timezone.utc)))

    # ---- scorecard ---------------------------------------------------------------------------------

    def scorecard(self) -> dict[str, Any]:
        closed = {p.id for p in self.repo.periods() if p.closed_at}
        mine = self.refresh([g for g in self.goals_for(self.actor) if g.period_id not in closed])
        answer = [g for g in self.visible_goals() if g.awaiting_id == self.actor and g.period_id not in closed]
        since = self.today - timedelta(days=7)
        changes: list[dict[str, Any]] = []
        for g in mine:
            for e in self.repo.events(g.id):
                if e.at.date() >= since:
                    changes.append({"on": e.at.date(), "goal_id": g.id,
                                    "text": f"{g.title}: {e.action.replace('_', ' ')} by {e.actor_name}"
                                            + (f" ({e.note})" if e.note else "")})
            pre = self.prefill(g.id)
            if pre["delta"]:
                changes.append({"on": self.today, "goal_id": g.id, "text": f"{g.title}: {pre['text']}"})
        tickets = self.repo.overdue_tickets(self.actor, self.today)
        for t in tickets:
            if t["due_on"] >= since:
                changes.append({"on": t["due_on"], "goal_id": None,
                                "text": f"Ticket #{t['number']} became overdue: {t['title']}"})
        changes.sort(key=lambda c: c["on"], reverse=True)
        return {"goals": mine, "to_answer": answer, "kpis": self.values.kpis_for(self.actor),
                "projects": self.repo.projects_of(self.actor), "overdue_tickets": tickets, "changes": changes[:30]}


def _plain(v: Any) -> Any:
    return v.isoformat() if isinstance(v, date) else str(v) if isinstance(v, UUID) else v


# ---- Postgres ---------------------------------------------------------------------------------------

_GOAL_COLS = [f.name for f in fields(Goal)]
_FLOATS = ("target", "baseline", "projected")


def _floats(d: dict[str, Any], keys: Sequence[str]) -> dict[str, Any]:
    return {k: float(v) if k in keys and v is not None else v for k, v in d.items()}


class SqlRepo:
    """Tenant-scoped by RLS. Column names are the dataclass field names (module constants, never user input)."""

    def __init__(self, s: TenantSession) -> None:
        self.s = s
        self._goals: Optional[dict[UUID, Goal]] = None    # one request reads the list many times

    def _insert(self, table: str, obj: Any) -> None:
        data = asdict(obj)
        cols = ", ".join(data)
        marks = ", ".join(f"cast(:{k} as jsonb)" if k == "changes" else f":{k}" for k in data)
        if "changes" in data:
            data["changes"] = json.dumps(data["changes"])
        execute(self.s, f"insert into {table} (tenant_id, {cols}) values (:_tenant, {marks})",
                _tenant=self.s.tenant_id, **data)

    def _all(self, cls: type, table: str, tail: str, **params: Any) -> list[Any]:
        cols = [f.name for f in fields(cls)]
        floats = (*_FLOATS, "value", "previous")
        return [cls(**_floats(dict(r._mapping), floats))
                for r in rows(self.s, f"select {', '.join(cols)} from {table} {tail}", **params)]

    def settings(self) -> Settings:
        r = one_or_none(self.s, "select period_kind, peers_see_goals from goal_setting where tenant_id = :t",
                        t=self.s.tenant_id)
        return Settings(r.period_kind, r.peers_see_goals) if r else Settings()

    def save_settings(self, v: Settings) -> Settings:
        execute(self.s, "insert into goal_setting (tenant_id, period_kind, peers_see_goals) values (:t, :k, :p) "
                        "on conflict (tenant_id) do update set period_kind = :k, peers_see_goals = :p, "
                        "updated_at = now()", t=self.s.tenant_id, k=v.period_kind, p=v.peers_see_goals)
        return v

    def periods(self) -> list[Period]:
        return self._all(Period, "goal_period", "order by starts_on desc limit 200")

    def add_period(self, p: Period) -> Period:
        self._insert("goal_period", p)
        return p

    def save_period(self, p: Period) -> Period:
        execute(self.s, "update goal_period set closed_at = :c where id = :id", c=p.closed_at, id=p.id)
        return p

    def _load(self) -> dict[UUID, Goal]:
        if self._goals is None:
            self._goals = {g.id: g for g in self._all(Goal, "goal", "order by id limit :n", n=MAX_GOALS)}
        return self._goals

    def goals(self) -> list[Goal]:
        return list(self._load().values())

    def add(self, g: Goal) -> Goal:
        self._insert("goal", g)
        self._load()[g.id] = g
        return g

    def save(self, g: Goal) -> Goal:
        sets = ", ".join(f"{c} = :{c}" for c in _GOAL_COLS if c != "id")
        execute(self.s, f"update goal set {sets}, updated_at = now() where id = :id", **asdict(g))
        self._load()[g.id] = g
        return g

    def events(self, goal_id: UUID) -> list[Event]:
        return self._all(Event, "goal_event", "where goal_id = :g order by at, id limit 500", g=goal_id)

    def add_event(self, e: Event) -> None:
        self._insert("goal_event", e)

    def checkins(self, goal_id: UUID) -> list[CheckIn]:
        return self._all(CheckIn, "goal_checkin", "where goal_id = :g order by period_start desc limit 200", g=goal_id)

    def put_checkin(self, c: CheckIn) -> CheckIn:
        execute(self.s, "delete from goal_checkin where goal_id = :g and period_start = :p",
                g=c.goal_id, p=c.period_start)
        self._insert("goal_checkin", c)
        return c

    def project_exists(self, project_id: UUID) -> bool:
        return one_or_none(self.s, "select 1 from project where id = :id", id=project_id) is not None

    def project_progress(self, project_id: UUID) -> Optional[float]:
        r = one_or_none(self.s, "select p.status, count(m.id) as n, count(m.done_on) as done from project p "
                                "left join project_milestone m on m.project_id = p.id where p.id = :id "
                                "group by p.status", id=project_id)
        if r is None:
            return None
        if r.status == "done":
            return 1.0
        return r.done / r.n if r.n else None

    def projects_of(self, user_id: UUID) -> list[dict[str, Any]]:
        return [dict(r._mapping) for r in rows(
            self.s, "select id, line_id, title, status, due_date from project where owner_id = :u "
                    "and status not in ('done', 'dropped') order by due_date nulls last, id limit 50", u=user_id)]

    def overdue_tickets(self, user_id: UUID, today: date) -> list[dict[str, Any]]:
        return [dict(r._mapping) for r in rows(
            self.s, "select t.id, t.number, t.title, t.due_on, t.priority from ticket t where t.due_on < :d "
                    "and t.status not in ('done', 'verified') and (t.owner_id = :u or exists (select 1 from "
                    "ticket_assignee a where a.ticket_id = t.id and a.user_id = :u)) "
                    "order by t.due_on, t.number limit 50", d=today, u=user_id)]


__all__ = ["AGREEMENTS", "CADENCES", "CheckIn", "Event", "Goal", "GoalForbidden", "Goals", "HEALTH", "NoOrg",
           "NoValues", "OWNER_KINDS", "PERIOD_KINDS", "Period", "Settings", "SqlRepo"]
