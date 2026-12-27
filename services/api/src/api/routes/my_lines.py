"""My lines (brief 233): the line owner's cockpit. Read-only, except the caller's own weekly-summary opt-in.

GET /my-lines                    one card per line the caller's position owns (org chart, brief 223), "needs me most" first
GET /my-lines/{line_id}          the Owner tab: the card, people (solid and dotted), handover notes, this week's wins
PUT /my-lines/weekly-summary     opt in or out of the Monday message (sent by the worker through brief 204's channels)

Every number comes from a fixed rule (``rules.my_lines``). No AI. Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from rules import my_lines as R

from .. import downtime as downtime_api
from ..db import tenant_db
from ..deps import require

router = APIRouter(prefix="/my-lines", tags=["my-lines"])


class MyLineOwner(BaseModel):
    user_id: str
    name: str
    department: Optional[str]


class MyLineConnect(BaseModel):
    message: str
    href: str


class MyLineDowntime(BaseModel):
    today: Optional[float]
    week: Optional[float]
    normal_day: Optional[float]
    week_normal: Optional[float]
    today_over: bool
    week_over: bool
    source: downtime_api.SourceName = "none"
    week_start: Optional[datetime] = None
    until: Optional[datetime] = None
    other: Optional[downtime_api.DowntimeOtherOut] = None


class MyLineOee(BaseModel):
    value: Optional[float]
    goal: Optional[float]
    below: bool


class MyLineLoss(BaseModel):
    label: str
    machine_id: Optional[str]
    machine_name: Optional[str]
    minutes: float


class MyLineItem(BaseModel):
    id: str
    title: str
    detail: str
    href: str


class MyLineItems(BaseModel):
    count: int
    items: list[MyLineItem]


class MyLineGap(BaseModel):
    start: datetime
    end: datetime
    minutes: float


class MyLineTrust(BaseModel):
    status: Literal["trusted", "check", "not_enough_data"]
    label: str
    reasons: list[str]
    gaps: list[MyLineGap]
    minutes_affected: float


class MyLineCard(BaseModel):
    line_id: str
    name: str
    plant_id: str
    plant_name: str
    owner: Optional[MyLineOwner]
    has_data: bool
    connect: Optional[MyLineConnect]
    downtime: Optional[MyLineDowntime]
    oee: Optional[MyLineOee]
    biggest_loss: Optional[MyLineLoss]
    stops_waiting: int
    overdue_tickets: MyLineItems
    projects_at_risk: MyLineItems
    changes_waiting: MyLineItems
    trust: MyLineTrust
    machine_id: Optional[str]
    score: int
    why: list[str]


class MyLinesOut(BaseModel):
    lines: list[MyLineCard]
    rule: str
    normal_rule: str
    weekly_summary: bool
    as_of: datetime


class MyLinePerson(BaseModel):
    user_id: str
    name: str
    title: str
    department: Optional[str]
    tie: Literal["owner", "solid", "dotted"]


class MyLineShiftReport(BaseModel):
    id: str
    shift_name: str
    shift_day: date
    lead_notes: Optional[str]
    signed_name: Optional[str]


class MyLineNote(BaseModel):
    at: datetime
    incident: str
    text: str
    from_name: Optional[str]


class MyLineHandover(BaseModel):
    report: Optional[MyLineShiftReport]
    notes: list[MyLineNote]


class MyLineWin(BaseModel):
    id: str
    title: str
    href: str
    minutes_per_day: Optional[float]


class MyLineWeek(BaseModel):
    changeovers: int
    rounds_late: int
    rounds_skipped: int


class MyLineOut(BaseModel):
    card: MyLineCard
    normal_rule: str
    people: list[MyLinePerson]
    handover: MyLineHandover
    wins: list[MyLineWin]
    week: MyLineWeek


class MyLinesWeekly(BaseModel):
    enabled: bool


class SqlSource:
    """One tenant session per request."""

    def __init__(self, s: Any):
        from store import my_lines as st

        self.s, self.st = s, st
        self.org = st.load_org(s)

    def owned(self, user_id: str) -> list[Any]:
        return self.st.lines(self.s, self.st.owned_line_ids(self.org, user_id))

    def line(self, line_id: str) -> Optional[Any]:
        return next(iter(self.st.lines(self.s, [line_id])), None)

    def facts(self, line: Any, now: datetime) -> Any:
        return self.st.line_facts(self.s, self.org, line, now=now)

    def people(self, line_id: str) -> list[dict[str, Any]]:
        return self.st.people(self.org, line_id)

    def handover(self, line_id: str, now: datetime) -> dict[str, Any]:
        return self.st.handover(self.s, line_id, now=now)

    def week(self, line: Any, now: datetime) -> dict[str, int]:
        return self.st.week_activity(self.s, line, now=now)

    def weekly_on(self) -> bool:
        return self.st.summary_on(self.s)

    def set_weekly(self, on: bool) -> None:
        self.st.set_summary(self.s, on)


@contextmanager
def _source(principal: Any) -> Iterator[Any]:
    with tenant_db(principal) as s:
        yield SqlSource(s)


def get_now() -> datetime:
    """Overridable in tests."""
    return datetime.now(timezone.utc)


def _me(principal: Any) -> str:
    if principal.kind != "user" or principal.user_id is None:
        raise HTTPException(403, "My lines is for signed-in people.")
    return str(principal.user_id)


@router.get("", response_model=MyLinesOut)
def my_lines(principal=Depends(require("plant:read")), now: datetime = Depends(get_now)) -> MyLinesOut:
    me = _me(principal)
    with _source(principal) as src:
        cards = R.rank(R.card(src.facts(x, now), now) for x in src.owned(me))
        weekly = src.weekly_on()
    return MyLinesOut(lines=cards, rule=R.RULE, normal_rule=R.NORMAL_RULE, weekly_summary=weekly, as_of=now)


@router.put("/weekly-summary", response_model=MyLinesWeekly)
def weekly_summary(body: MyLinesWeekly, principal=Depends(require("plant:read"))) -> MyLinesWeekly:
    _me(principal)
    with _source(principal) as src:
        src.set_weekly(body.enabled)
        return MyLinesWeekly(enabled=src.weekly_on())


@router.get("/{line_id}", response_model=MyLineOut)
def my_line(line_id: UUID, principal=Depends(require("plant:read")), now: datetime = Depends(get_now)) -> MyLineOut:
    _me(principal)
    with _source(principal) as src:
        line = src.line(str(line_id))
        if line is None:
            raise HTTPException(404, "Line not found")
        facts = src.facts(line, now)
        return MyLineOut(card=R.card(facts, now), normal_rule=R.NORMAL_RULE, people=src.people(line.id),
                         handover=src.handover(line.id, now),
                         wins=R.wins(facts.projects, facts.tickets, today=now.date()), week=src.week(line, now))


__all__ = ["router", "get_now"]
