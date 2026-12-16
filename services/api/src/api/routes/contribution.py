"""Contribution record and one-pagers (brief 229).

GET  /contribution/settings                        the company switch, and whether I may change it
PUT  /contribution/settings                        off, direct reports only, or the whole chain (owners and admins)
GET  /contribution/people/{id}?period=&view=       one person's record (view=record) or one-pager data (one_pager)
GET  /contribution/people/{id}/one-pager.pdf       the one-pager as a PDF
PUT  /contribution/people/{id}/note                my own note, or (from above) the manager's note
GET  /contribution/people/{id}/access              who has viewed and exported it
GET  /contribution/team?period=&scope=&sort=       the people I can collect one-pagers for, by name or department
GET  /contribution/team/one-pagers?format=pdf|zip  their one-pagers, one combined file or a set

The module is off until an admin turns it on. A record is seen by the person, their chain above and admins, and is the
same for all of them. Every view and export is written to the audit log. There is no score and no ranking; no AI writes
or summarises anything about a person. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from parser.core.errors import AppError
from pydantic import BaseModel, Field
from rules import contribution as R

from ..db import tenant_db
from ..deps import require

router = APIRouter(prefix="/contribution", tags=["contribution"])
View = Literal["record", "one_pager"]
PERIOD = Query(None, max_length=7)


class ContributionOff(AppError):
    code = "CONTRIBUTION_OFF"


class SortNotAllowed(AppError):
    code = "CONTRIBUTION_SORT_NOT_ALLOWED"


class ContributionSettings(BaseModel):
    mode: Literal["off", "direct_reports", "chain"]
    is_admin: bool
    me: str


class ContributionSettingsIn(BaseModel):
    mode: Literal["off", "direct_reports", "chain"]


class ContributionPerson(BaseModel):
    id: str
    name: str
    title: str
    department: Optional[str]
    department_key: Optional[str]
    manager: Optional[str]


class ContributionPeriod(BaseModel):
    key: str
    label: str
    start: date
    end: date


class ContributionSource(BaseModel):
    label: str
    href: str
    detail: str
    on: Optional[date]


class ContributionMetric(BaseModel):
    key: str
    group: str
    label: str
    value: Optional[float]
    display: str
    sentence: str
    context: str
    sources: list[ContributionSource]


class ContributionWin(BaseModel):
    title: str
    href: str
    role: str
    on: date
    minutes_per_month: float
    savings_per_month: Optional[float]


class ContributionGoal(BaseModel):
    id: str
    title: str
    state: str
    due: date
    href: str
    checkins_kept: int
    checkins_due: int


class ContributionWorkload(BaseModel):
    open_items: int
    open_tickets: int
    open_projects: int
    open_goals: int
    lines_owned: int
    sentence: str


class ContributionLine(BaseModel):
    id: str
    name: str
    href: str
    trust: str
    baseline_oee: Optional[float]
    plant_oee: Optional[float]
    stop_rate: Optional[float]
    plant_stop_rate: Optional[float]
    window: str
    sentence: str


class ContributionContext(BaseModel):
    workload: ContributionWorkload
    lines: list[ContributionLine]


class ContributionBar(BaseModel):
    label: str
    value: float


class ContributionTrendPoint(BaseModel):
    label: str
    lines: Optional[float]
    plant: Optional[float]


class ContributionCharts(BaseModel):
    wins_over_time: list[ContributionBar]
    goals_status: list[ContributionBar]
    work_by_kind: list[ContributionBar]
    line_trend: list[ContributionTrendPoint]


class ContributionNote(BaseModel):
    text: str
    author: str
    updated_at: Optional[datetime]


class ContributionNotes(BaseModel):
    person: Optional[ContributionNote] = None
    manager: Optional[ContributionNote] = None


class ContributionMay(BaseModel):
    """About the viewer, not the person: the only part that differs between viewers."""
    write_person_note: bool
    write_manager_note: bool


class ContributionRecord(BaseModel):
    person: ContributionPerson
    period: ContributionPeriod
    metrics: list[ContributionMetric]
    top_wins: list[ContributionWin]
    goals: list[ContributionGoal]
    open_goals: list[ContributionGoal]
    context: ContributionContext
    charts: ContributionCharts
    notes: ContributionNotes
    footer: str
    may: ContributionMay


class ContributionNoteIn(BaseModel):
    period: str = Field(max_length=7)
    text: str = Field(max_length=2000)


class ContributionAccess(BaseModel):
    who: str
    action: str                    # viewed_record | viewed_one_pager | exported
    at: datetime
    period: Optional[str]


class ContributionAccessLog(BaseModel):
    items: list[ContributionAccess]


class ContributionTeamMember(BaseModel):
    id: str
    name: str
    title: str
    department: Optional[str]


class ContributionTeam(BaseModel):
    period: ContributionPeriod
    scope: str
    sort: str
    total: int
    people: list[ContributionTeamMember]
    next_cursor: Optional[str]


ACTIONS = {"contribution.record.viewed": "viewed_record", "contribution.one_pager.viewed": "viewed_one_pager",
           "contribution.one_pager.exported": "exported"}


class SqlSource:
    """One tenant session per request: the org (223), this brief's tables and the facts."""

    def __init__(self, s: Any):
        from store import audit, org
        from store import contribution as st

        self.s, self.st, self._audit = s, st, audit
        self.org = org.load(s)
        self._admin: Optional[bool] = None

    def mode(self) -> str:
        return self.st.get_mode(self.s)

    def set_mode(self, mode: str) -> str:
        return self.st.set_mode(self.s, mode)

    def is_admin(self) -> bool:
        if self._admin is None:                       # asked once per person in a team list
            self._admin = self.st.is_admin(self.s)
        return self._admin

    def facts(self, person: str) -> dict[str, Any]:
        return self.st.facts(self.s, UUID(person))

    def lines(self) -> dict[str, Any]:
        return self.st.lines(self.s)

    def production(self, start: date, end: date) -> tuple[list[Any], list[Any]]:
        return self.st.production(self.s, start, end)

    def quality(self, line_id: str, end: date, now: datetime) -> Any:
        return self.st.line_quality(self.s, line_id, end, now)

    def notes(self, person: str, period: str) -> dict[str, Any]:
        return self.st.notes(self.s, UUID(person), period)

    def save_note(self, person: str, period: str, side: str, text: str, author: str) -> None:
        self.st.save_note(self.s, UUID(person), period, side, text, author)

    def audit(self, action: str, person: str, period: str, **detail: Any) -> None:
        self._audit.record(self.s, action, target_table=self.st.TARGET, target_id=person,
                           detail={"period": period, **detail})

    def access_log(self, person: str) -> list[Any]:
        return self.st.access_log(self.s, UUID(person))


@contextmanager
def _sql_source(principal: Any) -> Iterator[Any]:
    with tenant_db(principal) as s:
        yield SqlSource(s)


def get_source_factory() -> Any:
    return _sql_source


def _now() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def _open(principal: Any, factory: Any) -> Iterator[tuple[Any, str]]:
    """(source, my user id). Records are for people, not API keys."""
    if principal.kind != "user" or principal.user_id is None:
        raise HTTPException(403, "These pages are for signed-in people.")
    with factory(principal) as src:
        yield src, str(principal.user_id)


def _on(src: Any) -> str:
    mode = src.mode()
    if mode == "off":
        raise ContributionOff("The contribution record is turned off for this company. An owner or admin can turn it on.")
    return mode


def _period(key: Optional[str]) -> R.Period:
    try:
        return R.parse_period(key, _now().date())
    except R.BadPeriod as e:
        raise HTTPException(422, str(e))


def _name(src: Any, user_id: str) -> str:
    person = src.org.people.get(user_id)
    return (person.name if person else None) or f"Member {user_id[-4:]}"


def _may_view(src: Any, mode: str, me: str, person: str) -> bool:
    org = src.org
    return R.may_view(mode, me, person, can_see=org.can_see(me, person), is_admin=src.is_admin(),
                      in_chain=person in org.subtree(me), is_direct=org.manager_of(person) == me)


def _open_person(src: Any, me: str, person: str) -> str:
    """The mode, when I may see this person. Anyone else is a plain 404, so nobody can be probed for."""
    mode = _on(src)
    known = person == me or person in src.org.people or src.org.position_of(person) is not None
    if not known or not _may_view(src, mode, me, person):
        raise HTTPException(404, "Person not found")
    return mode


def _identity(src: Any, person: str) -> dict[str, Any]:
    pos, dept, boss = src.org.position_of(person), src.org.department_of(person), src.org.manager_of(person)
    return {"id": person, "name": _name(src, person), "title": pos.title if pos else "",
            "department": dept.name if dept else None, "department_key": dept.key if dept else None,
            "manager": _name(src, boss) if boss else None}


class _Plant:
    """The rows every record on the same period shares, read once."""

    def __init__(self, src: Any, period: R.Period):
        self.src, self.period, self.now = src, period, _now()
        self.lines = src.lines()
        self.runs, self.stops = src.production(period.start - timedelta(days=R.BASELINE_DAYS), period.end)
        self._quality: dict[str, Any] = {}

    def quality(self, line_id: str) -> Any:
        if line_id not in self._quality:
            self._quality[line_id] = self.src.quality(line_id, self.period.end, self.now)
        return self._quality[line_id]


def _record(plant: _Plant, person: str) -> dict[str, Any]:
    src = plant.src
    f = SimpleNamespace(**src.facts(person), today=plant.now.date(), lines=plant.lines, runs=plant.runs,
                        stops=plant.stops, quality={},
                        owned_line_ids=sorted({o.target_id for o in src.org.owned_by(person) if o.kind == "line"}))
    f.quality = {x: plant.quality(x) for x in R.primary_lines(f)}
    out = R.build(_identity(src, person), f, plant.period)
    out["notes"] = src.notes(person, plant.period.key)
    return out


@router.get("/settings", response_model=ContributionSettings)
def settings(principal=Depends(require("plant:read")), factory=Depends(get_source_factory)) -> ContributionSettings:
    with _open(principal, factory) as (src, me):
        return ContributionSettings(mode=src.mode(), is_admin=src.is_admin(), me=me)


@router.put("/settings", response_model=ContributionSettings)
def save_settings(body: ContributionSettingsIn, principal=Depends(require("plant:write")),
                  factory=Depends(get_source_factory)) -> ContributionSettings:
    with _open(principal, factory) as (src, me):
        if not src.is_admin():
            raise HTTPException(403, "Only owners and admins can turn the contribution record on or off.")
        return ContributionSettings(mode=src.set_mode(body.mode), is_admin=True, me=me)


@router.get("/people/{person_id}", response_model=ContributionRecord)
def person_record(person_id: str, period: Optional[str] = PERIOD, view: View = "record",
                  principal=Depends(require("plant:read")), factory=Depends(get_source_factory)) -> ContributionRecord:
    with _open(principal, factory) as (src, me):
        mode = _open_person(src, me, person_id)
        p = _period(period)
        out = _record(_Plant(src, p), person_id)
        src.audit(f"contribution.{view}.viewed", person_id, p.key)
        org = src.org
        boss = org.manager_of(person_id) == me if mode == "direct_reports" else person_id in org.subtree(me)
        return ContributionRecord(**out, may={"write_person_note": me == person_id,
                                              "write_manager_note": me != person_id and boss})


def _file(records: list[dict[str, Any]], fmt: str, stem: str) -> Response:
    import reports

    data = reports.render_one_pagers_zip(records) if fmt == "zip" else reports.render_one_pagers_pdf(records)
    return Response(data, media_type="application/zip" if fmt == "zip" else "application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{stem}.{fmt}"',
                             "Cache-Control": "no-store"})


@router.get("/people/{person_id}/one-pager.pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def person_pdf(person_id: str, period: Optional[str] = PERIOD, principal=Depends(require("plant:read")),
               factory=Depends(get_source_factory)) -> Response:
    import reports

    with _open(principal, factory) as (src, me):
        _open_person(src, me, person_id)
        p = _period(period)
        out = _record(_Plant(src, p), person_id)
        response = _file([out], "pdf", reports.one_pager_stem(out))
        src.audit("contribution.one_pager.exported", person_id, p.key, format="pdf")
        return response


@router.put("/people/{person_id}/note", status_code=204, response_class=Response)
def save_note(person_id: str, body: ContributionNoteIn, principal=Depends(require("plant:read")),
              factory=Depends(get_source_factory)) -> Response:
    with _open(principal, factory) as (src, me):
        mode = _open_person(src, me, person_id)
        p = _period(body.period)
        if me == person_id:
            side = "person"
        elif (src.org.manager_of(person_id) == me if mode == "direct_reports" else person_id in src.org.subtree(me)):
            side = "manager"
        else:
            raise HTTPException(403, "The manager's note is written by someone the person reports to.")
        src.save_note(person_id, p.key, side, body.text.strip(), _name(src, me))
    return Response(status_code=204)


@router.get("/people/{person_id}/access", response_model=ContributionAccessLog)
def access_log(person_id: str, principal=Depends(require("plant:read")),
               factory=Depends(get_source_factory)) -> ContributionAccessLog:
    with _open(principal, factory) as (src, me):
        _open_person(src, me, person_id)
        return ContributionAccessLog(items=[
            ContributionAccess(who=_name(src, str(r.user_id)), action=ACTIONS.get(r.action, r.action), at=r.at,
                               period=(r.detail or {}).get("period")) for r in src.access_log(person_id)])


def _team(src: Any, me: str, request: Request, scope: str, sort: str) -> list[dict[str, Any]]:
    mode = _on(src)
    try:
        R.check_team_params([k for k in request.query_params.keys() if k not in ("cursor", "limit")], sort)
    except R.SortNotAllowed as e:
        raise SortNotAllowed(str(e))
    below = src.org.subtree(me, direct_only=scope == "direct" or mode == "direct_reports")
    people = [_identity(src, str(u)) for u in dict.fromkeys(below) if str(u) != me and _may_view(src, mode, me, str(u))]
    return R.order_people(people, sort)


@router.get("/team", response_model=ContributionTeam)
def team(request: Request, period: Optional[str] = PERIOD, scope: Literal["direct", "all"] = "direct",
         sort: str = Query("name", max_length=40), cursor: Optional[str] = Query(None, max_length=64),
         limit: int = Query(R.MAX_TEAM, ge=1, le=R.MAX_TEAM), principal=Depends(require("plant:read")),
         factory=Depends(get_source_factory)) -> ContributionTeam:
    with _open(principal, factory) as (src, me):
        people = _team(src, me, request, scope, sort)
        p = _period(period)
        ids = [x["id"] for x in people]
        start = ids.index(cursor) + 1 if cursor in ids else 0
        page = people[start:start + limit]
        return ContributionTeam(
            period={"key": p.key, "label": p.label, "start": p.start, "end": p.end}, scope=scope, sort=sort,
            total=len(people), people=page,
            next_cursor=page[-1]["id"] if page and start + limit < len(people) else None)


@router.get("/team/one-pagers", response_class=Response,
            responses={200: {"content": {"application/pdf": {}, "application/zip": {}}}})
def team_one_pagers(request: Request, period: Optional[str] = PERIOD, scope: Literal["direct", "all"] = "direct",
                    sort: str = Query("name", max_length=40), format: Literal["pdf", "zip"] = "pdf",
                    principal=Depends(require("plant:read")), factory=Depends(get_source_factory)) -> Response:
    with _open(principal, factory) as (src, me):
        people = _team(src, me, request, scope, sort)
        p = _period(period)
        if not people:
            raise HTTPException(404, "Nobody reports to you, so there is nothing to collect.")
        if len(people) > R.MAX_TEAM:
            raise HTTPException(422, f"At most {R.MAX_TEAM} one-pagers at once. Pick direct reports instead.")
        plant = _Plant(src, p)
        records = [_record(plant, x["id"]) for x in people]
        response = _file(records, format, f"one-pagers-{p.key}")
        for x in people:
            src.audit("contribution.one_pager.exported", x["id"], p.key, format=format)
        return response


__all__ = ["SqlSource", "get_source_factory", "router"]
