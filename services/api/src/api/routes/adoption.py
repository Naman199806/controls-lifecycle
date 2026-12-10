"""Adoption (brief 148): are the techs actually using Racklore when a stop happens?

GET /lines/{id}/adoption?days=30              team view: stops handled with Racklore, by shift / day / channel / role,
                                              median minutes from stop start to first use, and nudges
GET /lines/{id}/adoption?view=coaching        the same plus the per-person coaching view: the line's owners and
                                              company owners/admins only (403 for anyone else). Never ranked.

Signals come from records we already keep (store.adoption, read-only); every number and nudge is decided by the fixed
rules in rules.adoption, and each nudge cites the records it points to. No AI here. Read-only toward PLCs, MES, CMMS.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from rules import adoption as ad

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["adoption"])

DEFAULT_DAYS = 30
MAX_DAYS = 92


def get_adoption_now() -> datetime:
    return datetime.now(timezone.utc)


# ---- response models (prefixed: OpenAPI names never collide) -------------------------------------------------

class AdoptionHandledOut(BaseModel):
    stops: int
    handled: int
    share: Optional[float]
    handled_ids: list[str]
    unhandled_ids: list[str]


class AdoptionStopOut(BaseModel):
    id: str
    started_at: datetime
    ended_at: Optional[datetime]
    machine_id: Optional[str]
    shift: Optional[str]
    day: str
    handled: bool
    first_use_at: Optional[datetime]
    minutes_to_first_use: Optional[float]
    channels: list[str]


class AdoptionGroupOut(BaseModel):
    key: str
    stops: int
    handled: int
    share: Optional[float]
    uses: int
    median_minutes: Optional[float]


class AdoptionChannelOut(BaseModel):
    channel: str
    label: str
    uses: int
    failures: int
    people: int


class AdoptionRoleOut(BaseModel):
    role: str
    members: int
    active: int
    uses: int


class AdoptionKindOut(BaseModel):
    kind: str
    label: str
    uses: int


class AdoptionPersonOut(BaseModel):
    display_name: str
    role: str
    uses: int
    stops_helped: int
    last_used_at: Optional[datetime]
    channels: list[str]


class AdoptionTryOut(BaseModel):
    key: str
    label: str


class AdoptionNudgeOut(BaseModel):
    rule: str
    audience: Literal["team", "coach"]
    title: str
    detail: str
    try_this: list[AdoptionTryOut]
    refs: list[str]
    source: str


class AdoptionOut(BaseModel):
    line_id: UUID
    view: Literal["team", "coaching"]
    coaching_available: bool
    days: int
    start: datetime
    end: datetime
    handled: AdoptionHandledOut
    median_minutes: Optional[float]
    stops: list[AdoptionStopOut]
    by_shift: list[AdoptionGroupOut]
    by_day: list[AdoptionGroupOut]
    by_channel: list[AdoptionChannelOut]
    by_role: list[AdoptionRoleOut]
    kinds: list[AdoptionKindOut]
    people: Optional[list[AdoptionPersonOut]]
    nudges: list[AdoptionNudgeOut]
    has_shift_calendar: bool
    has_chat_channel: bool
    source: str


# ---- mapping -------------------------------------------------------------------------------------------------

def _group(g: ad.GroupRow) -> AdoptionGroupOut:
    return AdoptionGroupOut(key=g.key, stops=g.stops, handled=g.handled, share=g.share, uses=g.uses,
                            median_minutes=g.median_minutes)


def report_out(line_id: UUID, view: str, coaching_available: bool, days: int, r: ad.AdoptionReport, *,
               has_calendar: bool, has_chat: bool) -> AdoptionOut:
    return AdoptionOut(
        line_id=line_id, view=view, coaching_available=coaching_available, days=days, start=r.start, end=r.end,
        handled=AdoptionHandledOut(stops=r.handled.stops, handled=r.handled.handled, share=r.handled.share,
                                   handled_ids=list(r.handled.handled_ids), unhandled_ids=list(r.handled.unhandled_ids)),
        median_minutes=r.median_minutes,
        stops=[AdoptionStopOut(id=s.id, started_at=s.started_at, ended_at=s.ended_at, machine_id=s.machine_id,
                               shift=s.shift, day=s.day.isoformat(), handled=s.handled, first_use_at=s.first_use_at,
                               minutes_to_first_use=s.minutes_to_first_use, channels=list(s.channels))
               for s in r.stops],
        by_shift=[_group(g) for g in r.by_shift], by_day=[_group(g) for g in r.by_day],
        by_channel=[AdoptionChannelOut(channel=c.channel, label=c.label, uses=c.uses, failures=c.failures,
                                       people=c.people) for c in r.by_channel],
        by_role=[AdoptionRoleOut(role=x.role, members=x.members, active=x.active, uses=x.uses) for x in r.by_role],
        kinds=[AdoptionKindOut(kind=k, label=ad.KIND_LABELS[k], uses=r.kinds.get(k, 0)) for k in ad.KINDS],
        people=None if r.people is None else [
            AdoptionPersonOut(display_name=p.display_name, role=p.role, uses=p.uses, stops_helped=p.stops_helped,
                              last_used_at=p.last_used_at, channels=list(p.channels)) for p in r.people],
        nudges=[AdoptionNudgeOut(rule=n.rule, audience=n.audience, title=n.title, detail=n.detail,
                                 try_this=[AdoptionTryOut(key=t.key, label=t.label) for t in n.try_this],
                                 refs=list(n.refs), source=n.source) for n in r.nudges],
        has_shift_calendar=has_calendar, has_chat_channel=has_chat, source=r.source)


def line_report(data, *, start: datetime, end: datetime, now: datetime, coach: bool) -> tuple[ad.AdoptionReport, bool]:
    """store.adoption.LineAdoptionData -> rules.adoption report (and whether the calendar could be used)."""
    cal = ad.calendar_from_rows(data.calendar_tz, data.calendar_shifts)
    stops = [ad.StopIn(id=s.id, started_at=s.started_at, ended_at=s.ended_at, machine_id=s.machine_id)
             for s in data.stops]
    uses = [ad.UseIn(id=u.id, at=u.at, kind=u.kind, channel=u.channel, user_key=u.user_id, machine_id=u.machine_id,
                     ok=u.ok) for u in data.uses]
    members = [ad.MemberIn(user_key=m.user_id, display_name=m.display_name, role=m.role, joined_at=m.joined_at)
               for m in data.members]
    return ad.compute(stops, uses, members, start=start, end=end, now=now, calendar=cal,
                      chat_channel=data.chat_channel, coach=coach, ever_used=data.ever_used), cal is not None


def window(now: datetime, days: int) -> dict[str, datetime]:
    start = now - timedelta(days=days)
    return dict(since=start, until=now, uses_since=start - ad.GRACE_BEFORE,
                uses_until=now + ad.OPEN_STOP_LIMIT + ad.GRACE_AFTER)


@router.get("/lines/{line_id}/adoption", response_model=AdoptionOut)
def line_adoption(line_id: UUID, days: int = Query(DEFAULT_DAYS, ge=1, le=MAX_DAYS),
                  view: Literal["team", "coaching"] = Query("team"),
                  principal=Depends(require("plant:read")), now: datetime = Depends(get_adoption_now)) -> AdoptionOut:
    from store import adoption as sa
    w = window(now, days)
    with tenant_db(principal) as s:
        data = sa.line_data(s, line_id, **w)
    if view == "coaching" and not data.can_coach:
        raise HTTPException(status_code=403, detail="The coaching view is for the line's owners and company admins")
    r, has_cal = line_report(data, start=w["since"], end=w["until"], now=now, coach=view == "coaching")
    return report_out(line_id, view, data.can_coach, days, r, has_calendar=has_cal, has_chat=data.chat_channel)
