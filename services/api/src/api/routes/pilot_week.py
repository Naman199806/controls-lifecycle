"""Weekly pilot check-in (brief 147): one page per live pilot for the founder's weekly call. Platform admin only.

Platform admin (scope ``admin``):
GET  /admin/pilots                        every live pilot (a pilot plan whose clock runs), its week and a red / amber /
                                          green status from the same rules as the page (cursor paged)
GET  /admin/pilots/{plan_id}?week=n       the one-page check-in for pilot week n (default: this week)
GET  /admin/pilots/{plan_id}/text?week=n  the same page as short plain text to paste into an email

Every number and every "thing to raise" comes from ``rules.pilot_week`` (fixed rules, each pointing at its record);
the impact comes from ``rules.impact`` (brief 140) when that module is installed, else the page says it is not
computed yet. Nothing here sends anything: Racklore never emails the plant. No AI. Read-only toward the plant: this
route only reads, and nothing here writes to a PLC, MES or CMMS.

The reads run in a service session (the founder looks across tenants), always naming the tenant in every query.
They live in ``PilotWeekSource`` here because this brief owns no store module; see the PR integration notes.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator, Optional, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from rules.pilot_week import (EvidencePoint, PilotWeek, PilotWeekImpact, PilotWeekInput, PilotWeekInputError,
                              WeekAnswer, WeekCriterion, WeekStop, check_in, plain_text)

from .. import downtime as downtime_api
from ..db import get_engine
from ..deps import require

router = APIRouter(tags=["pilot-week"])
ADMIN = Depends(require("admin"))
BASELINE_DAYS = 30                  # rules.impact's baseline window: the 30 days before the pilot start
MAX_STOPS = 5000
MAX_ANSWERS = 20000


# ---- reading the records ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LivePilot:
    plan_id: UUID
    tenant_id: UUID
    tenant: str
    plant: str
    line: str
    line_id: UUID
    start: date
    end: date


class Source(Protocol):
    def live_pilots(self, s: Any, *, after: Optional[UUID], limit: int) -> list[LivePilot]: ...
    def live_pilot(self, s: Any, plan_id: UUID) -> Optional[LivePilot]: ...
    def criteria(self, s: Any, p: LivePilot) -> list[WeekCriterion]: ...
    def stops(self, s: Any, p: LivePilot, *, since: date, until: date) -> list[WeekStop]: ...
    def answers(self, s: Any, p: LivePilot, *, since: date, until: date) -> list[WeekAnswer]: ...
    def records(self, s: Any, p: LivePilot, *, since: date, until: date) -> Any: ...


def _rows(s: Any, sql: str, **params: Any) -> list[Any]:
    from sqlalchemy import text

    return list(s.conn.execute(text(sql), params))


def _midnight(d: date) -> datetime:
    return datetime.combine(d, datetime.min.time(), tzinfo=timezone.utc)


def _ts(v: Any) -> Optional[datetime]:
    if v is None:
        return None
    t = v if isinstance(v, datetime) else datetime.fromisoformat(str(v))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


_LIVE = ("select p.id, p.tenant_id, t.name as tenant, pl.name as plant, l.name as line, p.line_id, p.start_date, "
         "p.end_date from plan p join tenant t on t.id = p.tenant_id join plant pl on pl.id = p.plant_id "
         "join line l on l.id = p.line_id where p.kind = 'pilot' and p.status = 'active'")


def _live(r: Any) -> LivePilot:
    return LivePilot(plan_id=r.id, tenant_id=r.tenant_id, tenant=r.tenant, plant=r.plant, line=r.line,
                     line_id=r.line_id, start=r.start_date, end=r.end_date)


class SqlSource:
    """Read-only SQL over plan, pilot_criteria, incident, incident_event, answer_record and answer_feedback."""

    def live_pilots(self, s: Any, *, after: Optional[UUID], limit: int) -> list[LivePilot]:
        where = "" if after is None else " and p.id > :after"
        return [_live(r) for r in _rows(s, f"{_LIVE}{where} order by p.id limit :n", after=after, n=limit)]

    def live_pilot(self, s: Any, plan_id: UUID) -> Optional[LivePilot]:
        r = _rows(s, f"{_LIVE} and p.id = :id", id=plan_id)
        return _live(r[0]) if r else None

    def criteria(self, s: Any, p: LivePilot) -> list[WeekCriterion]:
        out = []
        for r in _rows(s, "select criterion, target, evidence, met, confirmed_at from pilot_criteria "
                          "where tenant_id = :t and plan_id = :p order by position limit 10", t=p.tenant_id, p=p.plan_id):
            ev = r.evidence if isinstance(r.evidence, list) else json.loads(r.evidence or "[]")
            points = [EvidencePoint(at=_ts(e["added_at"]), value=e.get("value"), ref=e.get("ref"))
                      for e in ev if e.get("added_at")]
            out.append(WeekCriterion(key=r.criterion, target=float(r.target), evidence=points,
                                     confirmed_met=r.met if r.confirmed_at is not None else None))
        return out

    def stops(self, s: Any, p: LivePilot, *, since: date, until: date) -> list[WeekStop]:
        rs = _rows(s, "select i.id, i.machine_id, i.fault_code, i.started_at, i.resolved_at, "
                      "(select count(*) from incident_event e where e.tenant_id = i.tenant_id and e.incident_id = i.id "
                      "and e.kind = 'ai_suggestion') as ai from incident i where i.tenant_id = :t and i.line_id = :l "
                      "and i.started_at >= :a and i.started_at < :b order by i.started_at, i.id limit :n",
                   t=p.tenant_id, l=p.line_id, a=_midnight(since), b=_midnight(until + timedelta(days=1)), n=MAX_STOPS)
        return [WeekStop(id=str(r.id), start=_ts(r.started_at), end=_ts(r.resolved_at),
                         machine=None if r.machine_id is None else str(r.machine_id), fault_code=r.fault_code,
                         ai_events=int(r.ai)) for r in rs]

    def records(self, s: Any, p: LivePilot, *, since: date, until: date) -> Any:
        """Both records of the line's downtime (``store.downtime``), for ``rules.downtime`` to choose from."""
        from store import downtime

        return downtime.line_records(s, p.line_id, _midnight(since), _midnight(until + timedelta(days=1)))

    def answers(self, s: Any, p: LivePilot, *, since: date, until: date) -> list[WeekAnswer]:
        rs = _rows(s, "select r.id, r.machine_id, r.created_at, (select f.verdict from answer_feedback f "
                      "where f.tenant_id = r.tenant_id and f.answer_id = r.id order by f.updated_at desc, f.id desc "
                      "limit 1) as verdict from answer_record r where r.tenant_id = :t and r.line_id = :l "
                      "and r.created_at >= :a and r.created_at < :b order by r.created_at, r.id limit :n",
                   t=p.tenant_id, l=p.line_id, a=_midnight(since), b=_midnight(until + timedelta(days=1)), n=MAX_ANSWERS)
        return [WeekAnswer(id=str(r.id), shown_at=_ts(r.created_at),
                           machine=None if r.machine_id is None else str(r.machine_id), verdict=r.verdict) for r in rs]


def _source() -> Source:
    return SqlSource()


@contextmanager
def admin_session() -> Iterator[Any]:
    """Service session (the founder reads across tenants; every query names the tenant). Overridable in tests."""
    import store

    with store.service_session(get_engine()) as ss:
        yield ss


def get_pilot_week_today() -> date:
    """Overridable in tests."""
    return datetime.now(timezone.utc).date()


# ---- impact (brief 140) -----------------------------------------------------------------------------------------

SAME_STOP = timedelta(minutes=30)    # rules.downtime.MATCH_MINUTES: a Racklore stop job and a record are one stop


def counted_stops(records: Any, jobs: list[WeekStop], start: date, until: date) -> tuple[list[WeekStop], Any, Any]:
    """The line's stops as ``rules.downtime`` counts them: the baseline's (30 days before the pilot) and the pilot's,
    each carrying the Racklore stop job (incident) that matches it. Returns (stops, baseline, pilot)."""
    from rules import downtime as rule

    first = _midnight(start)
    b, a, _ = rule.choose_pair(records, (first - timedelta(days=BASELINE_DAYS), first),
                               (first, _midnight(until + timedelta(days=1))))
    out = []
    for x in {(x.source, x.id): x for x in (*b.records, *a.records)}.values():
        job = next((j for j in jobs if j.machine == x.machine_id and abs(j.start - x.started_at) <= SAME_STOP), None)
        out.append(WeekStop(id=job.id if job else x.id, start=x.started_at, end=x.ended_at, machine=x.machine_id,
                            fault_code=x.reason_code or (job.fault_code if job else None),
                            ai_events=job.ai_events if job else 0,
                            ref=f"incident:{job.id}" if job else f"{x.source}:{x.id}"))
    return sorted(out, key=lambda s: (s.start, s.id)), b, a


def impact_for(start: date, today: date, stops: list[WeekStop]) -> Optional[PilotWeekImpact]:
    """``rules.impact`` over the 30 days before the pilot against the pilot so far. None until that rule is installed."""
    try:
        from rules import impact as ri
    except ImportError:
        return None
    baseline, pilot = ri.pilot_windows(start, today)
    r = ri.compute(baseline=baseline, pilot=pilot,
                   stops=[ri.ImpactStop(start=x.start, end=x.end, machine=x.machine, fault_code=x.fault_code,
                                        ref=x.ref or f"incident:{x.id}") for x in stops])
    return PilotWeekImpact(status=r.status, headline=ri.headline(r),
                           recovered_minutes_per_month=r.recovered_minutes_per_month,
                           mttr_before_minutes=r.mttr_before_minutes, mttr_after_minutes=r.mttr_after_minutes,
                           repeat_stops_before=r.repeat_stops_before, repeat_stops_after=r.repeat_stops_after,
                           notes=[c.message for c in r.checks if not c.ok], method_version=r.method_version)


# ---- building a page --------------------------------------------------------------------------------------------

def _need_admin(principal: Any) -> None:
    """Belt and braces: the dependency already checked the scope; a platform admin holds `admin`."""
    if not principal.has_scope("admin"):
        raise HTTPException(403, "Not allowed to perform this action")


class PilotWeekOut(PilotWeek):
    downtime: Optional[downtime_api.DowntimeOut] = Field(
        default=None, description="The pilot week's downtime, from the record rules.downtime picks")


def _week_downtime(records: Any, page: PilotWeek) -> Optional[downtime_api.DowntimeOut]:
    from rules import downtime as rule

    d = rule.choose(records, _midnight(page.window.start), _midnight(page.window.end + timedelta(days=1)))
    return None if d.source == rule.NONE else downtime_api.out(d)


def _page(src: Source, s: Any, p: LivePilot, today: date, week: Optional[int]) -> PilotWeekOut:
    as_of = min(max(today, p.start), p.end)
    since = p.start - timedelta(days=BASELINE_DAYS)
    jobs = src.stops(s, p, since=since, until=as_of)
    records = src.records(s, p, since=since, until=as_of)
    stops, before, during = counted_stops(records, jobs, p.start, as_of)
    switched = "none" not in (before.source, during.source) and before.source != during.source
    if before.source == during.source == "none":
        stops = jobs                      # no stop log and no work orders: the stops logged in Racklore are all there is
    impact = impact_for(p.start, as_of, stops)
    if switched and impact is not None:
        from rules.downtime import source_words

        impact = PilotWeekImpact(
            status="source_changed", headline=(
                f"The source changed: the baseline is counted {source_words([before.source])}, the pilot "
                f"{source_words([during.source])}. Nothing is converted, so there is no recovered number."),
            method_version=impact.method_version)
    inp = PilotWeekInput(plan_id=str(p.plan_id), line_id=str(p.line_id), start=p.start, end=p.end, today=today,
                         criteria=src.criteria(s, p), stops=[x for x in stops if x.start.date() >= p.start],
                         answers=src.answers(s, p, since=p.start, until=as_of),
                         impact=impact, tenant=p.tenant, plant=p.plant, line=p.line)
    try:
        page = check_in(inp, week)
    except PilotWeekInputError as e:
        raise HTTPException(422, str(e)) from e
    return PilotWeekOut(**dict(page), downtime=_week_downtime(records, page))


def _one(plan_id: UUID, today: date, week: Optional[int]) -> PilotWeekOut:
    src = _source()
    with admin_session() as s:
        p = src.live_pilot(s, plan_id)
        if p is None:
            raise HTTPException(404, "No live pilot with that id")
        return _page(src, s, p, today, week)


class PilotWeekListItem(BaseModel):
    plan_id: str
    tenant: str
    plant: str
    line: str
    start: date
    end: date
    week: int
    weeks_total: int
    pilot_day: int
    status: str
    status_reason: str
    to_raise: int


class PilotWeekListOut(BaseModel):
    items: list[PilotWeekListItem]
    next_cursor: Optional[str]


@router.get("/admin/pilots", response_model=PilotWeekListOut)
def list_live_pilots(cursor: Optional[str] = Query(None, max_length=64), limit: int = Query(50, ge=1, le=200),
                     today: date = Depends(get_pilot_week_today), principal=ADMIN) -> PilotWeekListOut:
    _need_admin(principal)
    try:
        after = None if cursor is None else UUID(cursor)
    except ValueError as e:
        raise HTTPException(422, "cursor is not valid") from e
    src = _source()
    items = []
    with admin_session() as s:
        live = src.live_pilots(s, after=after, limit=limit + 1)
        for p in live[:limit]:
            page = _page(src, s, p, today, None)
            items.append(PilotWeekListItem(plan_id=str(p.plan_id), tenant=p.tenant, plant=p.plant, line=p.line,
                                           start=p.start, end=p.end, week=page.week, weeks_total=page.weeks_total,
                                           pilot_day=page.pilot_day, status=page.status,
                                           status_reason=page.status_reason, to_raise=len(page.to_raise)))
    nxt = str(live[limit - 1].plan_id) if len(live) > limit else None
    return PilotWeekListOut(items=items, next_cursor=nxt)


@router.get("/admin/pilots/{plan_id}", response_model=PilotWeekOut)
def get_pilot_week(plan_id: UUID = Path(...), week: Optional[int] = Query(None, ge=1, le=60),
                   today: date = Depends(get_pilot_week_today), principal=ADMIN) -> PilotWeekOut:
    _need_admin(principal)
    return _one(plan_id, today, week)


@router.get("/admin/pilots/{plan_id}/text", response_class=PlainTextResponse)
def get_pilot_week_text(plan_id: UUID = Path(...), week: Optional[int] = Query(None, ge=1, le=60),
                        today: date = Depends(get_pilot_week_today), principal=ADMIN) -> PlainTextResponse:
    """Plain text to paste into the founder's own email. Racklore never sends it."""
    _need_admin(principal)
    return PlainTextResponse(plain_text(_one(plan_id, today, week)))


__all__ = ["LivePilot", "SqlSource", "impact_for", "router"]
