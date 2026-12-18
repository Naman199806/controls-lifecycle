"""The weekly review runs the meeting (brief 241): agenda, meeting mode, attendance, notes, actions, summary, follow-up.

POST /review-meetings                           open (or find) the meeting of a line, department or plant for a week; the agenda is built by fixed rules
GET  /review-meetings/{id}                      the meeting: agenda, attendance, actions, last week's actions with their state
PUT  /review-meetings/{id}/attendance           who was there
POST /review-meetings/{id}/start | /close       meeting mode on / the meeting is over (the summary is then final)
POST /review-meetings/{id}/items                the owner adds an item
PUT  /review-meetings/{id}/order                the owner reorders
PATCH /review-meetings/{id}/items/{item_id}     notes and time spent (anyone in the meeting); hide, rename (the owner)
POST /review-meetings/{id}/actions              a decision, or an action that becomes a ticket with an owner and a due date, in one step
POST /review-meetings/{id}/carried/{action_id}  close one of last week's actions: done, late (kept, with a reason) or dropped (with a reason)
GET  /review-meetings/{id}/summary              the one-page summary
POST /review-meetings/{id}/summary/send         send it through the notification pipeline (brief 204), once

Every agenda item names the rule that put it there (rules.review_meeting). No model decides or words anything. Read-only
toward plant systems: an action is one of our own tickets; nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from rules import project_health as H
from rules import review_meeting as M
from rules import weekly_review as wr
from rules.kpi_library import get_def

from ..core.errors import error_body
from ..core.permissions import require_permission
from ..db import tenant_db
from ..deps import require

from .weekly_review import router  # the same router: the meeting lives next to the weekly review it runs

MAX_SCOPE_LINES = 25
Kind = Literal["line", "department", "plant"]


class ReviewMtgScopeIn(BaseModel):
    scope_kind: Kind
    scope_ref: str = Field(min_length=1, max_length=80, description="Line id, department key or plant id")
    plant_id: Optional[UUID] = Field(default=None, description="Needed for a department")
    week: Optional[date] = Field(default=None, description="Any day of the week reviewed; default the last finished week")
    author_name: str = Field(default="", max_length=120, description="Who sets the meeting up (its owner)")


class ReviewMtgPersonIn(BaseModel):
    id: Optional[UUID] = None
    name: str = Field(min_length=1, max_length=120)


class ReviewMtgAttendanceIn(BaseModel):
    people: list[ReviewMtgPersonIn] = Field(max_length=60)


class ReviewMtgItemAddIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    planned_seconds: int = Field(default=120, ge=0, le=3600)


class ReviewMtgOrderIn(BaseModel):
    item_ids: list[UUID] = Field(max_length=60)


class ReviewMtgItemPatchIn(BaseModel):
    notes: Optional[str] = Field(default=None, max_length=M.MAX_NOTES)
    spent_seconds: Optional[int] = Field(default=None, ge=0, le=86400)
    hidden: Optional[bool] = None
    planned_seconds: Optional[int] = Field(default=None, ge=0, le=3600)
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)


class ReviewMtgActionIn(BaseModel):
    kind: Literal["decision", "action"]
    text: str = Field(max_length=M.MAX_TEXT + 200)
    item_id: Optional[UUID] = None
    owner: Optional[ReviewMtgPersonIn] = None
    due_on: Optional[date] = None
    author_name: str = Field(default="", max_length=120, description="Who raised it (shown on the ticket)")


class ReviewMtgCloseIn(BaseModel):
    outcome: Literal["done", "late", "dropped"]
    reason: str = Field(default="", max_length=M.MAX_TEXT + 200)


class ReviewMtgItemOut(BaseModel):
    id: str
    position: int
    kind: str
    title: str
    rule: str
    facts: list[dict[str, Any]]
    planned_seconds: int
    spent_seconds: int
    notes: str
    hidden: bool
    added_by_owner: bool


class ReviewMtgActionOut(BaseModel):
    id: str
    item_id: Optional[str]
    kind: str
    text: str
    owner_id: Optional[str]
    owner_name: str
    due_on: Optional[date]
    ticket_id: Optional[str]
    ticket_number: Optional[str]
    outcome: str
    outcome_reason: str


class ReviewMtgCarriedOut(BaseModel):
    id: str
    text: str
    owner_name: str
    due_on: Optional[date]
    state: str                          # done | late | open
    reason: str
    ticket_id: Optional[str]
    ticket_number: Optional[str]
    from_week: date


class ReviewMtgMeetingOut(BaseModel):
    id: str
    plant_id: str
    scope_kind: Kind
    scope_ref: str
    scope_name: str
    week_start: date
    status: str
    attendees: list[dict[str, Any]]
    started_at: Optional[datetime]
    closed_at: Optional[datetime]
    summary_sent_at: Optional[datetime]
    owner_name: str
    is_owner: bool
    items: list[ReviewMtgItemOut]
    actions: list[ReviewMtgActionOut]
    carried: list[ReviewMtgCarriedOut]
    quiet: list[str]
    planned_seconds: int
    created: bool


class ReviewMtgSummaryOut(BaseModel):
    title: str
    attendees: list[str]
    items: list[dict[str, Any]]
    decisions: list[str]
    actions: list[dict[str, Any]]
    carried: list[dict[str, Any]]
    text: str
    sent_at: Optional[datetime]
    final: bool


class ReviewMtgSentOut(BaseModel):
    sent: bool
    sent_at: Optional[datetime]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _store():
    import store
    from store import weekly_review as sw

    return store, sw


def _problem(status: int, code: str, message: str) -> JSONResponse:
    """The standard error body with this route's stable code (docs/error-codes.md)."""
    return JSONResponse(status_code=status, content=error_body(code, message), headers={"x-error-code": code})


def _fail(e: Exception) -> JSONResponse:
    if isinstance(e, M.MeetingError):
        return _problem(422, e.code, e.message)
    return _problem(403, getattr(e, "code", "FORBIDDEN"), str(e))


def _reviewed_week(s: Any, sw: Any, scope: Any, when: Optional[date], now: datetime) -> date:
    tz = "UTC"
    if scope.line_ids:
        tz = sw.line_ref(s, scope.line_ids[0]).tz
    wk = wr.week_of(when, tz) if when else wr.snapshot_week(now, tz)
    return wk.monday


def _scope_numbers(s: Any, sw: Any, scope: Any, monday: date, now: datetime) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """KPI rows and losses for the scope's week, from the weekly review's own rules. A plant averages its lines."""
    from datetime import timedelta

    reports = []
    for lid in scope.line_ids[:MAX_SCOPE_LINES]:
        line = sw.line_ref(s, lid)
        wk = wr.week_for_monday(monday, line.tz)
        snap = sw.get_snapshot(s, lid, monday)
        if snap:
            reports.append(snap["report"])
        else:
            reports.append(wr.from_store(sw.read_inputs(s, line, start=wk.start, end=wk.end, due_before=monday + timedelta(days=7)), wk, generated_at=now))
    goals = sw.plant_goal_targets(s, scope.plant_id) if scope.kind != "department" else {}
    kpis: list[dict[str, Any]] = []
    for key, label in (("availability", "Availability"), ("performance", "Performance"), ("quality", "Quality"), ("oee", "OEE")):
        rows = [k for r in reports for k in r.get("kpis", []) if k["key"] == key and k.get("value") is not None]
        if not rows:
            continue
        moves = [k["vs_last_points"] for k in rows if k.get("vs_last_points") is not None]
        t = goals.get(key)
        kpis.append({"key": key, "label": label, "value": round(sum(k["value"] for k in rows) / len(rows) * 100, 2),
                     "vs_last_points": round(sum(moves) / len(moves), 2) if moves else None,
                     "target": None if t is None else (t if t > 1 else t * 100)})
    losses: dict[str, dict[str, Any]] = {}
    for r in reports:
        for it in r.get("losses", {}).get("items", []):
            row = losses.setdefault(it["key"], {"key": it["key"], "label": it["label"], "minutes": 0, "stops": 0})
            row["minutes"] += it["minutes"]
            row["stops"] += it.get("stops", 0)
    return kpis, list(losses.values())


def _health(s: Any, scope: Any, today: date) -> list[dict[str, Any]]:
    from store import project_health

    projects = _store()[1].scope_projects(s, scope)
    got = project_health.facts(s, [p["id"] for p in projects], H=H, kpi_def=get_def)
    out = []
    for p in projects:
        f = got.get(p["id"])
        if not f:
            continue
        h = H.assess(today=today, **f["inputs"])
        out.append({"id": str(p["id"]), "title": p["title"], "owner": p["owner"], "due_date": p["due_date"],
                    "health": h.health, "reason": h.reason})
    return out


def _agenda_facts(s: Any, sw: Any, scope: Any, monday: date, now: datetime, today: date) -> dict[str, Any]:
    kpis, losses = _scope_numbers(s, sw, scope, monday, now) if scope.line_ids else ([], [])
    return {"last_actions": sw.open_actions(s, scope, monday), "kpis": kpis, "losses": losses, "projects": _health(s, scope, today),
            "tickets": sw.overdue_tickets(s, scope, today), "book": sw.book_waiting(s, scope)}


def _out(s: Any, sw: Any, m: dict[str, Any], today: date, *, created: bool = False, quiet: Optional[list[str]] = None) -> ReviewMtgMeetingOut:
    scope = sw.scope_of(s, m["scope_kind"], m["scope_ref"], plant_id=UUID(m["plant_id"]))
    items = sw.list_items(s, UUID(m["id"]))
    actions = sw.list_actions(s, UUID(m["id"]))
    closed_here = sw.carried_closed(s, UUID(m["id"]))
    here = {a["id"] for a in closed_here}
    carried = [{"id": a["id"], "text": a["text"], "owner_name": a["owner_name"], "due_on": a["due_on"], "state": a["state"],
                "reason": a["outcome_reason"], "ticket_id": a["ticket_id"], "ticket_number": a["ticket_number"], "from_week": a["week_start"]}
               for a in M.carry_over([x for x in sw.open_actions(s, scope, m["week_start"]) if x["id"] not in here], today)]
    carried += [{"id": a["id"], "text": a["text"], "owner_name": a["owner_name"], "due_on": a["due_on"], "state": a["outcome"],
                 "reason": a["outcome_reason"], "ticket_id": a["ticket_id"], "ticket_number": a["ticket_number"], "from_week": a["week_start"]}
                for a in closed_here]
    if quiet is None:
        have = {i["kind"] for i in items}
        quiet = [M.TITLES[k] for k in M.TITLES if k not in have]
    return ReviewMtgMeetingOut(
        id=m["id"], plant_id=m["plant_id"], scope_kind=m["scope_kind"], scope_ref=m["scope_ref"], scope_name=m["scope_name"],
        week_start=m["week_start"], status=m["status"], attendees=m["attendees"], started_at=m["started_at"], closed_at=m["closed_at"],
        summary_sent_at=m["summary_sent_at"], owner_name=m["created_by_name"], is_owner=(not m["created_by"] or m["created_by"] == str(s.user_id)),
        items=[ReviewMtgItemOut(**i) for i in items], actions=[ReviewMtgActionOut(**{k: a[k] for k in ReviewMtgActionOut.model_fields}) for a in actions],
        carried=[ReviewMtgCarriedOut(**c) for c in carried], quiet=quiet, planned_seconds=sum(i["planned_seconds"] for i in items if not i["hidden"]),
        created=created)


def _person(principal: Any, name: str) -> tuple[UUID, str]:
    return UUID(str(principal.user_id)), (name or "").strip() or "Someone"


@router.post("/review-meetings", response_model=ReviewMtgMeetingOut)
def open_meeting(body: ReviewMtgScopeIn, principal=Depends(require("plant:write"))) -> ReviewMtgMeetingOut:
    store, sw = _store()
    now = _now()
    today = now.date()
    with tenant_db(principal) as s:
        scope = sw.scope_of(s, body.scope_kind, body.scope_ref, plant_id=body.plant_id)
        monday = _reviewed_week(s, sw, scope, body.week, now)
        found = sw.find_meeting(s, scope, monday)
        if found:
            return _out(s, sw, found, today)
        agenda = M.build_agenda(_agenda_facts(s, sw, scope, monday, now, today), today=today)
        items = [{"position": i.position, "kind": i.kind, "title": i.title, "rule": i.rule, "facts": i.facts, "planned_seconds": i.planned_seconds}
                 for i in agenda.items]
        m, created = sw.create_meeting(s, scope, monday, items, by=UUID(str(principal.user_id)) if principal.user_id else None,
                                       by_name=body.author_name)
        return _out(s, sw, m, today, created=created, quiet=agenda.quiet)


@router.get("/review-meetings/{meeting_id}", response_model=ReviewMtgMeetingOut)
def get_meeting(meeting_id: UUID, principal=Depends(require("plant:read"))) -> ReviewMtgMeetingOut:
    _, sw = _store()
    with tenant_db(principal) as s:
        return _out(s, sw, sw.get_meeting(s, meeting_id), _now().date())


@router.get("/review-meetings", response_model=ReviewMtgMeetingOut)
def find_meeting(scope_kind: Kind, scope_ref: str = Query(max_length=80), plant_id: Optional[UUID] = None, week: Optional[date] = None,
                 principal=Depends(require("plant:read"))) -> ReviewMtgMeetingOut:
    """The meeting of a scope and week if one was opened (404 otherwise): lets a page show it without making one."""
    _, sw = _store()
    now = _now()
    with tenant_db(principal) as s:
        scope = sw.scope_of(s, scope_kind, scope_ref, plant_id=plant_id)
        m = sw.find_meeting(s, scope, _reviewed_week(s, sw, scope, week, now))
        if m is None:
            raise HTTPException(404, "No meeting for that week yet")
        return _out(s, sw, m, now.date())


@router.put("/review-meetings/{meeting_id}/attendance", response_model=ReviewMtgMeetingOut)
def attendance(meeting_id: UUID, body: ReviewMtgAttendanceIn, principal=Depends(require("plant:write"))) -> ReviewMtgMeetingOut:
    _, sw = _store()
    with tenant_db(principal) as s:
        sw.set_attendance(s, meeting_id, [{"id": str(p.id) if p.id else None, "name": p.name} for p in body.people])
        return _out(s, sw, sw.get_meeting(s, meeting_id), _now().date())


@router.post("/review-meetings/{meeting_id}/start", response_model=ReviewMtgMeetingOut)
def start(meeting_id: UUID, principal=Depends(require("plant:write"))) -> ReviewMtgMeetingOut:
    _, sw = _store()
    with tenant_db(principal) as s:
        return _out(s, sw, sw.start_meeting(s, meeting_id), _now().date())


@router.post("/review-meetings/{meeting_id}/close", response_model=ReviewMtgMeetingOut)
def close(meeting_id: UUID, principal=Depends(require("plant:write"))) -> ReviewMtgMeetingOut:
    _, sw = _store()
    with tenant_db(principal) as s:
        return _out(s, sw, sw.close_meeting(s, meeting_id), _now().date())


@router.post("/review-meetings/{meeting_id}/items", response_model=ReviewMtgItemOut)
def add_item(meeting_id: UUID, body: ReviewMtgItemAddIn, principal=Depends(require("plant:write"))) -> ReviewMtgItemOut:
    _, sw = _store()
    with tenant_db(principal) as s:
        try:
            return ReviewMtgItemOut(**sw.add_item(s, meeting_id, body.title, planned_seconds=body.planned_seconds))
        except sw.MeetingForbidden as e:
            return _fail(e)


@router.put("/review-meetings/{meeting_id}/order", response_model=list[ReviewMtgItemOut])
def order(meeting_id: UUID, body: ReviewMtgOrderIn, principal=Depends(require("plant:write"))) -> list[ReviewMtgItemOut]:
    _, sw = _store()
    with tenant_db(principal) as s:
        try:
            current = [i["id"] for i in sw.list_items(s, meeting_id)]
            ids = M.reorder(current, [str(i) for i in body.item_ids])
            return [ReviewMtgItemOut(**i) for i in sw.set_order(s, meeting_id, ids)]
        except sw.MeetingForbidden as e:
            return _fail(e)


@router.patch("/review-meetings/{meeting_id}/items/{item_id}", response_model=ReviewMtgItemOut)
def patch_item(meeting_id: UUID, item_id: UUID, body: ReviewMtgItemPatchIn, principal=Depends(require("plant:write"))) -> ReviewMtgItemOut:
    _, sw = _store()
    with tenant_db(principal) as s:
        try:
            return ReviewMtgItemOut(**sw.update_item(s, meeting_id, item_id, **body.model_dump(exclude_unset=True)))
        except sw.MeetingForbidden as e:
            return _fail(e)


@router.post("/review-meetings/{meeting_id}/actions", response_model=ReviewMtgActionOut)
def add_action(meeting_id: UUID, body: ReviewMtgActionIn, principal=Depends(require_permission("tickets.create"))) -> ReviewMtgActionOut:
    """A decision is kept as written. An action needs an owner and may have a due date; it becomes a ticket on the same step."""
    from store import tickets

    _, sw = _store()
    now = _now()
    with tenant_db(principal) as s:
        m = sw.get_meeting(s, meeting_id)
        owner = (body.owner.id or UUID(str(principal.user_id)), body.owner.name) if body.owner else None
        try:
            text = M.check_action(body.kind, body.text, owner=owner, due_on=body.due_on, today=now.date())
        except M.MeetingError as e:
            return _fail(e)
        ticket_id = None
        if body.kind == "action":
            item_title = next((i["title"] for i in sw.list_items(s, meeting_id) if body.item_id and i["id"] == str(body.item_id)), "")
            spec = M.ticket_for_action(m, {"text": text, "due_on": body.due_on}, item_title=item_title)
            line = UUID(m["scope_ref"]) if m["scope_kind"] == "line" else None
            t = tickets.create(s, UUID(m["plant_id"]), title=spec["title"], by=_person(principal, body.author_name or (owner[1] if owner else "")), owner=owner,
                               description=spec["description"], kind=spec["kind"], line_id=line, due_on=spec["due_on"], source=spec["source"],
                               source_label=spec["source"]["label"])
            ticket_id = UUID(str(t["id"]))
        return ReviewMtgActionOut(**{k: v for k, v in sw.add_action(s, meeting_id, kind=body.kind, text=text, item_id=body.item_id, owner=owner,
                                                           due_on=body.due_on, ticket_id=ticket_id).items() if k in ReviewMtgActionOut.model_fields})


@router.post("/review-meetings/{meeting_id}/carried/{action_id}", response_model=ReviewMtgActionOut)
def close_carried(meeting_id: UUID, action_id: UUID, body: ReviewMtgCloseIn, principal=Depends(require("plant:write"))) -> ReviewMtgActionOut:
    _, sw = _store()
    with tenant_db(principal) as s:
        try:
            reason = M.check_outcome(body.outcome, body.reason)
        except M.MeetingError as e:
            return _fail(e)
        a = sw.close_action(s, action_id, meeting_id, body.outcome, reason)
        return ReviewMtgActionOut(**{k: a[k] for k in ReviewMtgActionOut.model_fields})


def _summary(s: Any, sw: Any, m: dict[str, Any], today: date) -> dict[str, Any]:
    carried = [{"text": a["text"], "owner_name": a["owner_name"], "state": a["outcome"], "reason": a["outcome_reason"]}
               for a in sw.carried_closed(s, UUID(m["id"]))]
    return M.summary(m, items=sw.list_items(s, UUID(m["id"])), actions=sw.list_actions(s, UUID(m["id"])), carried=carried)


@router.get("/review-meetings/{meeting_id}/summary", response_model=ReviewMtgSummaryOut)
def summary(meeting_id: UUID, principal=Depends(require("plant:read"))) -> ReviewMtgSummaryOut:
    _, sw = _store()
    with tenant_db(principal) as s:
        m = sw.get_meeting(s, meeting_id)
        return ReviewMtgSummaryOut(**_summary(s, sw, m, _now().date()), sent_at=m["summary_sent_at"], final=m["status"] == "closed")


@router.post("/review-meetings/{meeting_id}/summary/send", response_model=ReviewMtgSentOut)
def send_summary(meeting_id: UUID, principal=Depends(require("plant:write"))) -> ReviewMtgSentOut:
    """One event through the notification pipeline (204) to everyone who was there. After the meeting is closed, once."""
    _, sw = _store()
    with tenant_db(principal) as s:
        m = sw.get_meeting(s, meeting_id)
        if m["status"] != "closed":
            return _problem(409, "REVIEW_MEETING_NOT_CLOSED", "Close the meeting first: the summary is final then.")
        audience = [UUID(a["id"]) for a in m["attendees"] if a.get("id")]
        if not sw.mark_summary_sent(s, UUID(m["id"])):
            return ReviewMtgSentOut(sent=False, sent_at=sw.get_meeting(s, meeting_id)["summary_sent_at"])
        sw.emit_summary(s, m, f"Weekly review summary: {m['scope_name']}, week of {m['week_start'].isoformat()}",
                        _link(m), audience)
        return ReviewMtgSentOut(sent=True, sent_at=sw.get_meeting(s, meeting_id)["summary_sent_at"])


def _link(m: dict[str, Any]) -> str:
    base = {"line": "/lines/{r}/review", "department": "/departments/{r}/review", "plant": "/plant/{r}/review"}[m["scope_kind"]]
    return base.format(r=m["scope_ref"]) + f"?week={m['week_start'].isoformat()}&meeting=1"


__all__ = ["router"]
