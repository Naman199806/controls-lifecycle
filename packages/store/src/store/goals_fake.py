"""In-memory goals (docs/org-contract.md): the same ``Goals`` behaviour with no database.

``FakeGoals()`` is a seeded sample cascade for consumers (briefs 224, 226): ``goals_for``, ``goals_under``, ``checkins``.
``MemRepo`` alone backs tests of the real flow. All names and numbers are invented.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional
from uuid import UUID, uuid5

from .goals import CheckIn, Event, Goal, Goals, Period, Settings

_NS = UUID("00000000-0000-4000-8000-000000000225")


def sample_id(name: str) -> UUID:
    return uuid5(_NS, name)


class MemRepo:
    def __init__(self) -> None:
        self._settings = Settings()
        self._periods: dict[UUID, Period] = {}
        self._goals: dict[UUID, Goal] = {}
        self._events: list[Event] = []
        self._checkins: dict[tuple[UUID, date], CheckIn] = {}
        self.projects: dict[UUID, dict[str, Any]] = {}     # id -> {owner_id, title, status, progress, ...}
        self.tickets: list[dict[str, Any]] = []            # {owner_id, number, title, due_on, priority}

    def settings(self) -> Settings:
        return self._settings

    def save_settings(self, v: Settings) -> Settings:
        self._settings = v
        return v

    def periods(self) -> list[Period]:
        return list(self._periods.values())

    def add_period(self, p: Period) -> Period:
        self._periods[p.id] = p
        return p

    save_period = add_period

    def goals(self) -> list[Goal]:
        return list(self._goals.values())

    def add(self, g: Goal) -> Goal:
        self._goals[g.id] = g
        return g

    save = add

    def events(self, goal_id: UUID) -> list[Event]:
        return [e for e in self._events if e.goal_id == goal_id]

    def add_event(self, e: Event) -> None:
        self._events.append(e)

    def checkins(self, goal_id: UUID) -> list[CheckIn]:
        return sorted((c for c in self._checkins.values() if c.goal_id == goal_id),
                      key=lambda c: c.period_start, reverse=True)

    def put_checkin(self, c: CheckIn) -> CheckIn:
        self._checkins[(c.goal_id, c.period_start)] = c
        return c

    def project_exists(self, project_id: UUID) -> bool:
        return project_id in self.projects

    def project_progress(self, project_id: UUID) -> Optional[float]:
        return self.projects.get(project_id, {}).get("progress")

    def projects_of(self, user_id: UUID) -> list[dict[str, Any]]:
        return [{"id": pid, **{k: v for k, v in p.items() if k not in ("owner_id", "progress")}}
                for pid, p in self.projects.items() if p.get("owner_id") == user_id]

    def overdue_tickets(self, user_id: UUID, today: date) -> list[dict[str, Any]]:
        return [{k: v for k, v in t.items() if k != "owner_id"} for t in self.tickets
                if t["owner_id"] == user_id and t["due_on"] < today]


class FakeGoals(Goals):
    """Read side of the contract over a small sample: company -> plant -> maintenance -> a lead -> a technician.

    ``people`` maps the sample roles to user ids, so a consumer can line them up with its own org fake."""

    def __init__(self, repo: Optional[MemRepo] = None, **kw: Any) -> None:
        from . import goals as mod

        self.people = {r: sample_id(r) for r in ("director", "manager", "lead", "technician")}
        chain = list(self.people.values())

        class SampleOrg(mod.NoOrg):
            def manager_of(self, user_id: Any) -> Optional[UUID]:
                i = chain.index(user_id) if user_id in chain else 0
                return chain[i - 1] if i else None

            def subtree(self, user_id: Any, direct_only: bool = False) -> list[UUID]:
                if user_id not in chain:
                    return []
                below = chain[chain.index(user_id) + 1:]
                return below[:1] if direct_only else below

            def can_see(self, viewer_user_id: Any, person_user_id: Any) -> bool:
                return viewer_user_id == person_user_id or person_user_id in self.subtree(viewer_user_id)

        repo = repo or MemRepo()
        kw.setdefault("org", SampleOrg())
        kw.setdefault("rules", None)
        kw.setdefault("actor", self.people["manager"])
        super().__init__(repo, **kw)
        if not repo.goals():
            _seed(repo, self.people)


def _seed(repo: MemRepo, people: dict[str, UUID]) -> None:
    period = repo.add_period(Period(sample_id("2027-Q1"), "2027-Q1", date(2027, 1, 1), date(2027, 3, 31)))
    rows = [  # key, owner_kind, person, parent, baseline, target, status
        ("company", "company", "director", None, 1000, 900, "on_track"),
        ("plant", "plant", "director", "company", 1000, 900, "on_track"),
        ("maintenance", "department", "manager", "plant", 600, 520, "at_risk"),
        ("team", "team", "lead", "maintenance", 600, 520, "at_risk"),
        ("person", "person", "technician", "team", 200, 170, "off_track"),
    ]
    for key, kind, who, parent, baseline, target, status in rows:
        repo.add(Goal(
            id=sample_id("goal-" + key), kpi_key="downtime_minutes", project_id=None, owner_kind=kind,
            owner_id=people[who] if kind in ("team", "person") else sample_id(key), target=target, baseline=baseline,
            due=period.ends_on, parent_goal_id=sample_id("goal-" + parent) if parent else None, status=status,
            title="Recover downtime minutes", unit="min", direction="down", period_id=period.id,
            person_id=people[who], person_name=who.title() + " (sample)", owner_name=f"Sample {key}",
            agreement="accepted", awaiting_id=None, proposed_by=people["director"], cadence="weekly",
            start_on=period.starts_on, projected=None, has_data=False))
    repo.put_checkin(CheckIn(
        sample_id("checkin"), sample_id("goal-maintenance"), date(2027, 1, 11), "at_risk",
        "Sample: the filler guide failed twice.", 570, 590, people["manager"], "Manager (sample)",
        datetime(2027, 1, 12, tzinfo=timezone.utc)))


__all__ = ["FakeGoals", "MemRepo", "sample_id"]
