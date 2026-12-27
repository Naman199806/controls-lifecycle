"""In-memory stand-in for routes.pilot_week's record reader (brief 147). Synthetic data only."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

from downtime_fake import line_stops
from api.routes.pilot_week import LivePilot
from rules.pilot_week import EvidencePoint, WeekAnswer, WeekCriterion, WeekStop


def at(start: date, day: int, hour: int = 10) -> datetime:
    return datetime.combine(start + timedelta(days=day - 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=hour)


class FakePilotWeeks:
    def __init__(self) -> None:
        self.pilots: dict[UUID, LivePilot] = {}
        self.crits: dict[UUID, list[WeekCriterion]] = {}
        self.stop_rows: dict[UUID, list[WeekStop]] = {}
        self.answer_rows: dict[UUID, list[WeekAnswer]] = {}
        self.sessions = 0

    @contextmanager
    def session(self):
        self.sessions += 1
        yield object()

    def add(self, *, plant: str, line: str, start: date, tenant: str = "Synthetic Foods", pid: Optional[UUID] = None,
            criteria=(), stops=(), answers=()) -> LivePilot:
        p = LivePilot(plan_id=pid or uuid4(), tenant_id=uuid4(), tenant=tenant, plant=plant, line=line,
                      line_id=uuid4(), start=start, end=start + timedelta(days=29))
        self.pilots[p.plan_id] = p
        self.crits[p.plan_id] = list(criteria)
        self.stop_rows[p.plan_id] = list(stops)
        self.answer_rows[p.plan_id] = list(answers)
        return p

    # Source protocol
    def live_pilots(self, s: Any, *, after: Optional[UUID], limit: int) -> list[LivePilot]:
        ps = sorted(self.pilots.values(), key=lambda p: p.plan_id)
        return [p for p in ps if after is None or p.plan_id > after][:limit]

    def live_pilot(self, s: Any, plan_id: UUID) -> Optional[LivePilot]:
        return self.pilots.get(plan_id)

    def criteria(self, s: Any, p: LivePilot) -> list[WeekCriterion]:
        return self.crits[p.plan_id]

    def stops(self, s: Any, p: LivePilot, *, since: date, until: date) -> list[WeekStop]:
        return [x for x in self.stop_rows[p.plan_id] if since <= x.start.date() <= until]

    def records(self, s: Any, p: LivePilot, *, since: date, until: date):
        return line_stops()      # no stop log or work orders: the stops logged in Racklore stand

    def answers(self, s: Any, p: LivePilot, *, since: date, until: date) -> list[WeekAnswer]:
        return [x for x in self.answer_rows[p.plan_id] if since <= x.shown_at.date() <= until]


def crit(key: str, target: float, *points: tuple[datetime, float]) -> WeekCriterion:
    return WeekCriterion(key=key, target=target, evidence=[EvidencePoint(at=t, value=v) for t, v in points])


def daily_stops(start: date, first: int, last: int, *, ai: int = 1) -> list[WeekStop]:
    return [WeekStop(id=f"stop-{d}", start=at(start, d), end=at(start, d, 12), machine="M1", fault_code="F1",
                     ai_events=ai) for d in range(first, last + 1)]


def some_answers(start: date, day: int, n: int, verdict=None, prefix: str = "ans") -> list[WeekAnswer]:
    return [WeekAnswer(id=f"{prefix}-{day}-{i}", shown_at=at(start, day, 11), machine="M1", verdict=verdict)
            for i in range(n)]
