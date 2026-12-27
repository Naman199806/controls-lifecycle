"""Fix it from the map (brief 344): a stopped machine's card, "I'm on it", closing with the cause, and asking.

GET  /machines/{id}/help          what is wrong and since when, what fixed it before, the parts and where they are,
                                  what to do first (approved sources only), the manual page, who is on it
POST /machines/{id}/on-it         "I'm on it" (repeat-safe; 409 when somebody else is)
POST /machines/{id}/on-it/release let go: the person, or a lead. It also lets go after 5 minutes of running
GET  /lines/{id}/on-it            who is on what, for the map and the floor TV
POST /machines/{id}/fix           close with the cause: one ticket, closed as fixed, with its fault fix (retry-safe)
POST /machines/{id}/ask           nothing on record: a ticket routed to the right team by the routing rules

It joins tickets, fault fixes, stop reasons, routing, SOPs, manuals and spare stock; it decides nothing about parts and
no model writes any of it. "I'm on it" says who is helping: it is never counted, ranked or reported per person.
Read-only toward PLCs, MES and CMMS: nothing here restarts a machine or changes a stock count.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from rules.fault_match import FixRecord, Subject, match_all, normalise_alarm, normalise_code
from rules.machine_help import Past, history, released_by_running

from ..core.auth import require
from ..db import tenant_db
from .live import STALE_AFTER

router = APIRouter(tags=["machine-help"])

DOWN = ("stopped", "faulted")
#: a tap made with no signal is kept this long; an older one says nothing about who is helping now
TAP_KEPT = timedelta(hours=12)


class HelpHistoryOut(BaseModel):
    what: str
    source: Literal["ticket", "stop_reason"]
    times: int
    last_at: datetime
    dates: list[datetime]
    parts: list[str]
    ticket_number: Optional[int] = None
    href: Optional[str] = None
    lasting: Optional[Literal["lasting", "temporary"]] = Field(
        default=None, description="What the person said about that repair; null = not said (brief 359)")
    closed: bool = Field(default=False, description="A temporary repair a person has since closed")


class HelpPartOut(BaseModel):
    part: str
    catalog_number: str
    description: Optional[str] = None
    on_hand: Optional[int] = Field(default=None, description="null: the storeroom list has no row for this part")
    bin: Optional[str] = None
    counted_at: Optional[datetime] = None


class HelpStepOut(BaseModel):
    text: str
    source: Literal["sop", "manual", "fault_list", "problem_report"]
    name: Optional[str] = Field(default=None, description="The SOP title, manual file or list source")
    page: Optional[int] = None
    href: Optional[str] = None


class HelpManualOut(BaseModel):
    name: Optional[str] = None
    page: int
    href: str


class OnItOut(BaseModel):
    machine_id: UUID
    user_name: str
    taken_at: datetime
    mine: bool


class HelpRouteOut(BaseModel):
    team: str
    person: Optional[str] = None


class HelpOut(BaseModel):
    machine_id: UUID
    name: str
    state: str
    stopped: bool
    since: Optional[datetime] = None
    stop_id: Optional[UUID] = None
    fault_code: Optional[str] = None
    reason_text: Optional[str] = None
    history: list[HelpHistoryOut]
    parts: list[HelpPartOut]
    first_step: Optional[HelpStepOut] = None
    manual: Optional[HelpManualOut] = None
    ask: Optional[HelpRouteOut] = None
    on_it: Optional[OnItOut] = None
    can_release: bool = False


class LineOnItOut(BaseModel):
    claims: list[OnItOut]


class OnItTakeIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    at: Optional[datetime] = Field(default=None, description="When the person tapped, if it was sent later")


class OnItTakeOut(BaseModel):
    on_it: Optional[OnItOut] = None
    ran_again: bool = False


class OnItReleaseIn(BaseModel):
    at: Optional[datetime] = None


class MapFixIn(BaseModel):
    client_id: str = Field(min_length=8, max_length=80)
    your_name: str = Field(min_length=1, max_length=120)
    stop_id: Optional[UUID] = None
    cause: str = Field(default="", max_length=300)
    fix_text: str = Field(default="", max_length=1000)
    parts: list[str] = Field(default_factory=list, max_length=12)
    lasting: Optional[Literal["lasting", "temporary"]] = Field(
        default=None, description="One tap, not required; left out it shows as not said (brief 359)")


class MapAskIn(BaseModel):
    client_id: str = Field(min_length=8, max_length=80)
    your_name: str = Field(min_length=1, max_length=120)


class MapTicketOut(BaseModel):
    ticket_id: UUID
    ticket_number: int
    href: str
    team: Optional[str] = None
    person: Optional[str] = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


def _me(principal: Any) -> UUID:
    if principal.user_id is None:
        raise HTTPException(403, "This is for signed-in people.")
    return UUID(str(principal.user_id))


def _states(s: Any, ids: list[UUID], now: datetime) -> dict[UUID, tuple[str, Optional[datetime], Any]]:
    """Newest live state per machine; data that has gone quiet is "unknown", never running."""
    from store import live

    out = {}
    for mid, st in live.machine_states(s, ids).items():
        fresh = st.last_seen is not None and now - st.last_seen <= STALE_AFTER
        out[mid] = (st.state if fresh or st.state in DOWN else "unknown", st.since, st)
    return out


def _holding(s: Any, claims: list[Any], now: datetime) -> list[Any]:
    """The claims that still stand; one whose machine has run again for 5 minutes is deleted."""
    from store import machine_help as repo

    if not claims:
        return []
    ids = [c.machine_id for c in claims]
    states = _states(s, ids, now)
    stops = repo.stops_since(s, ids, min(c.taken_at for c in claims))
    kept = []
    for c in claims:
        state, since, _ = states.get(c.machine_id, ("unknown", None, None))
        mine = [x for x in stops.get(c.machine_id, []) if x[1] is None or x[1] > c.taken_at]
        if released_by_running(c.taken_at, mine, state=state, state_since=since, now=now):
            repo.release(s, c.machine_id)
        else:
            kept.append(c)
    return kept


def _on_it_out(c: Any, me: Optional[UUID]) -> OnItOut:
    return OnItOut(machine_id=c.machine_id, user_name=c.user_name, taken_at=c.taken_at, mine=c.user_id == me)


def _is_lead(s: Any, principal: Any, plant_id: UUID, line_id: UUID) -> bool:
    """A routing team's lead, the line's owner, or a lead, manager or admin in the access matrix."""
    from store import access, line_members, machine_help as repo

    from .access import viewer_of

    facts = access.facts(s)
    viewer = viewer_of(facts)
    if viewer.admin or (facts.org_configured and viewer.level != "individual"):
        return True
    member = line_members.my_role(s, line_id)
    return (member is not None and member.role == "owner") or repo.is_lead(s, plant_id, _me(principal))


class _Now:
    """What one machine is doing now, read the way the machine card reads it."""

    def __init__(self, s: Any, machine_id: UUID, now: datetime):
        from store import machine_help as repo

        from .machine_summary import _Build

        self.machine = repo.machine(s, machine_id)                  # 404 for another tenant's machine
        build = _Build(s, machine_id, now, now.replace(hour=0, minute=0, second=0, microsecond=0))
        self.state, self.since = build.current()
        self.fault_code = build.fault_code()
        self.stop = repo.open_stop(s, machine_id)
        live_state = build.state()
        self.reason_text = ((self.stop.reason_text if self.stop else None)
                            or (live_state.reason_text if live_state else None)) if self.state in DOWN else None
        self.stopped = self.state in DOWN
        if self.stopped and self.stop is not None:
            self.since = self.stop.started_at


def _history(s: Any, at: _Now) -> list[HelpHistoryOut]:
    from store import fault_history, machine_help as repo

    code, text = normalise_code(at.fault_code), normalise_alarm(at.reason_text)
    if not code and not text:
        return []
    model = fault_history.subject_for_machine(s, at.machine.id)["model"]
    subject = Subject(machine_id=str(at.machine.id), model=model, fault_code=at.fault_code, alarm_text=at.reason_text)
    found = fault_history.candidates(s, fault_code=at.fault_code, alarm_text=at.reason_text)
    fixes = [FixRecord(id=str(c["id"]), ticket_id=str(c["ticket_id"]),
                       machine_id=str(c["machine_id"]) if c["machine_id"] else None, model=c["model"],
                       fault_code=c["fault_code"], alarm_text=c["alarm_text"], cause=c["cause"], fix_text=c["fix_text"],
                       parts=tuple(c["parts"]), minutes=c["minutes"], fixed_by=c["fixed_by_name"],
                       fixed_at=c["fixed_at"], href=f"/tickets/{c['ticket_id']}")
             for c in found]
    numbers = {str(c["ticket_id"]): c["number"] for c in found}
    past = [Past(m.fix.fix_text.strip() or m.fix.cause, m.fix.fixed_at, "ticket", m.fix.ticket_id, m.fix.parts,
                 numbers.get(m.fix.ticket_id)) for m in match_all(subject, fixes)]
    for g in repo.past_reasons(s, at.machine.id, exclude=at.stop.id if at.stop else None):
        same = normalise_code(g.fault_code) == code if code else normalise_alarm(g.reason_text) == text
        if same:
            past.append(Past(f"{g.label}: {g.note}" if g.note else g.label, g.started_at, "stop_reason", str(g.stop_id)))
    found_past = history(past)
    from store import repairs

    said = repairs.answers_for(s, [("ticket", f.ref) for f in found_past if f.kind == "ticket"])
    out = []
    for f in found_past:
        r = said.get(("ticket", f.ref)) if f.kind == "ticket" else None
        out.append(HelpHistoryOut(what=f.what, source=f.kind, times=f.times, last_at=f.last_at, dates=list(f.dates),
                                  parts=list(f.parts), ticket_number=f.number,
                                  href=f"/tickets/{f.ref}" if f.kind == "ticket" else None,
                                  lasting=r.answer if r else None, closed=bool(r and r.closed_at)))
    return out


def _first_step(s: Any, at: _Now) -> tuple[Optional[HelpStepOut], Optional[HelpManualOut]]:
    """Only from a source a person approved, in this order: an approved SOP, the manual's fault table (checked by a
    person), the machine's own fault list, an approved problem report. The source is always named."""
    from store import fault_codes, machine_help as repo, problem_reports

    if not at.fault_code:
        return None, None
    mid = at.machine.id
    rows = fault_codes.lookup(s, mid, at.fault_code)
    paged = next((r for r in rows if r.source_document_id), None)
    link = f"/machines/{mid}/manuals?doc={paged.source_document_id}&page={paged.page}" if paged else None
    manual = HelpManualOut(name=paged.document_filename, page=paged.page, href=link) if paged else None

    sop = repo.approved_sop(s, mid, at.machine.line_id, at.fault_code)
    if sop:
        return HelpStepOut(text=sop.step, source="sop", name=sop.title, href=f"/sops/{sop.id}"), manual
    told = next((r for r in rows if r.remedy), None)
    if told:
        own = told is paged
        return HelpStepOut(text=told.remedy, source="manual", name=told.document_filename, page=told.page,
                            href=link if own else None), manual
    listed = repo.listed_fix(s, mid, at.fault_code)
    if listed:
        return HelpStepOut(text=listed[0], source="fault_list", name=listed[1]), manual
    for c in problem_reports.confirmed_knowledge(s, machine_id=mid, fault_code=at.fault_code, limit=5):
        if c.match == "machine_and_fault_code" and c.permanent_fixes:
            return HelpStepOut(text="; ".join(c.permanent_fixes), source="problem_report"), manual
    return None, manual


def _route(s: Any, at: _Now, now: datetime) -> Optional[HelpRouteOut]:
    """Who "Ask" would reach: the routing rules' answer for a work order on this machine and code."""
    from store import routing

    res = routing.route(routing.config(s, at.machine.plant_id), kind="work_order", fault_code=at.fault_code,
                        machine_id=at.machine.id, machine_name=at.machine.name, at=now)
    if res is None:
        return None
    return HelpRouteOut(team=res["team"]["name"], person=res["person"][1] if res["person"] else None)


@router.get("/machines/{machine_id}/help", response_model=HelpOut)
def machine_help(machine_id: UUID, principal=Depends(require("plant:read"))) -> HelpOut:
    from store import machine_help as repo

    now = _now()
    me = UUID(str(principal.user_id)) if principal.user_id is not None else None
    with tenant_db(principal) as s:
        at = _Now(s, machine_id, now)
        claim = repo.on_it(s, machine_id)
        claim = next(iter(_holding(s, [claim] if claim else [], now)), None)
        past = _history(s, at) if at.stopped else []
        first, manual = _first_step(s, at) if at.stopped else (None, None)
        parts = repo.stock_of(s, at.machine.plant_id, [p for h in past for p in h.parts]) if past else []
        ask = _route(s, at, now) if at.stopped and not past else None
        may = claim is not None and (claim.user_id == me or (me is not None and _is_lead(
            s, principal, at.machine.plant_id, at.machine.line_id)))
    return HelpOut(
        machine_id=machine_id, name=at.machine.name, state=at.state, stopped=at.stopped,
        since=at.since if at.stopped else None, stop_id=at.stop.id if at.stopped and at.stop else None,
        fault_code=at.fault_code if at.stopped else None, reason_text=at.reason_text, history=past,
        parts=[HelpPartOut(**vars(p)) for p in parts], first_step=first, manual=manual, ask=ask,
        on_it=_on_it_out(claim, me) if claim else None, can_release=may)


@router.get("/lines/{line_id}/on-it", response_model=LineOnItOut)
def line_on_it(line_id: UUID, principal=Depends(require("plant:read"))) -> LineOnItOut:
    from store import machine_help as repo

    me = UUID(str(principal.user_id)) if principal.user_id is not None else None
    with tenant_db(principal) as s:
        claims = _holding(s, repo.on_it_for_line(s, line_id), _now())
    return LineOnItOut(claims=[_on_it_out(c, me) for c in claims])


@router.post("/machines/{machine_id}/on-it", response_model=OnItTakeOut)
def take(machine_id: UUID, body: OnItTakeIn, principal=Depends(require("plant:write"))) -> OnItTakeOut:
    from store import machine_help as repo

    me, now = _me(principal), _now()
    at = min(_utc(body.at) or now, now)
    if now - at > TAP_KEPT:
        return OnItTakeOut(ran_again=True)
    with tenant_db(principal) as s:
        m = repo.machine(s, machine_id)
        repo.lock(s, machine_id)
        held = repo.on_it(s, machine_id)
        held = next(iter(_holding(s, [held] if held else [], now)), None)
        if held is not None:
            if held.user_id != me:
                raise HTTPException(409, f"{held.user_name} is already on it.")
            return OnItTakeOut(on_it=_on_it_out(held, me))
        state, since, _ = _states(s, [machine_id], now).get(machine_id, ("unknown", None, None))
        stops = repo.stops_since(s, [machine_id], at).get(machine_id, [])
        if released_by_running(at, stops, state=state, state_since=since, now=now):
            return OnItTakeOut(ran_again=True)                          # sent late: the machine has been running since
        return OnItTakeOut(on_it=_on_it_out(repo.take(s, m, me, body.your_name.strip(), at), me))


@router.post("/machines/{machine_id}/on-it/release", status_code=204)
def release(machine_id: UUID, body: OnItReleaseIn, principal=Depends(require("plant:write"))) -> None:
    from store import machine_help as repo

    me, now = _me(principal), _now()
    with tenant_db(principal) as s:
        m = repo.machine(s, machine_id)
        repo.lock(s, machine_id)
        held = repo.on_it(s, machine_id)
        # A release sent late must not take away a claim made after it.
        if held is None or held.taken_at > (_utc(body.at) or now):
            return
        if held.user_id != me and not _is_lead(s, principal, m.plant_id, m.line_id):
            raise HTTPException(403, f"Only {held.user_name} or a lead can release this.")
        repo.release(s, machine_id)


def _what(machine_name: str, code: Optional[str], text: Optional[str]) -> str:
    return f"{machine_name}: {' '.join(x for x in (code, text) if x) or 'stopped'}"[:200]


def _stop_facts(s: Any, at: _Now, stop_id: Optional[UUID]) -> tuple[Optional[UUID], Optional[str], Optional[str]]:
    """(stop, fault code, words) of the stop the person was looking at: it may have ended while they typed."""
    from store import machine_help as repo

    if stop_id is None:
        stop_id = at.stop.id if at.stop else None
    if stop_id is None:
        return None, at.fault_code, at.reason_text
    got = repo.stop_of(s, at.machine.id, stop_id)
    if got is None:
        raise HTTPException(404, "That stop is not one of this machine.")
    code = got.reason_code if got.reason_code not in (None, "", "0") else None
    return stop_id, (code or (at.fault_code if at.stop and at.stop.id == stop_id else None)), got.reason_text


@router.post("/machines/{machine_id}/fix", response_model=MapTicketOut)
def close_with_cause(machine_id: UUID, body: MapFixIn, principal=Depends(require("plant:write"))) -> MapTicketOut:
    from store import fault_history, machine_help as repo, tickets

    me, now = _me(principal), _now()
    by = (me, body.your_name.strip())
    with tenant_db(principal) as s:
        at = _Now(s, machine_id, now)
        repo.lock(s, machine_id)
        done = repo.ticket_by_client(s, machine_id, body.client_id)
        if done is not None and done.status in tickets.CLOSED:
            return MapTicketOut(ticket_id=done.id, ticket_number=done.number, href=f"/tickets/{done.id}")
        if not body.cause.strip() and not body.fix_text.strip():
            raise HTTPException(422, "Write the cause or what fixed it.")
        stop_id, code, text = _stop_facts(s, at, body.stop_id)
        if stop_id is not None and (other := repo.fix_of_stop(s, machine_id, stop_id)):
            raise HTTPException(409, f"{other[1]} already closed this stop (ticket #{other[0]}). Yours was not saved.")
        found = repo.open_ticket(s, machine_id, stop_id=stop_id, fault_code=code, kinds=("work_order",))
        if found is None:
            source = {"kind": "stop" if stop_id else "machine", "id": str(stop_id or machine_id),
                      "client_id": body.client_id}
            tid = tickets.create(s, at.machine.plant_id, title=_what(at.machine.name, code, text), by=by, owner=by,
                                 machine_id=machine_id, line_id=at.machine.line_id, fault_code=code,
                                 cause=body.cause.strip()[:300] or None, source=source)["id"]
        else:
            tid = found.id
        # The link marks the queued entry as done, and carries the stop's words so the next one matches without a code.
        tickets.add_link(s, tid, by, kind="related", target="alarm" if text else "stop", ref=body.client_id,
                         label=text or "Stop closed from the map")
        closed = tickets.set_status(s, tid, by, "done", close_reason="fixed")
        fault_history.record_fix(s, tid, by, cause=body.cause, fix_text=body.fix_text, parts=body.parts)
        if body.lasting is not None:
            from store import repairs

            repairs.answer(s, "ticket", tid, body.lasting, name=by[1])
        held = repo.on_it(s, machine_id)
        if held is not None and held.user_id == me:
            repo.release(s, machine_id)
    return MapTicketOut(ticket_id=tid, ticket_number=closed["number"], href=f"/tickets/{tid}")


@router.post("/machines/{machine_id}/ask", response_model=MapTicketOut)
def ask(machine_id: UUID, body: MapAskIn, principal=Depends(require("plant:write"))) -> MapTicketOut:
    from store import machine_help as repo, routing, tickets

    me, now = _me(principal), _now()
    by = (me, body.your_name.strip())
    with tenant_db(principal) as s:
        at = _Now(s, machine_id, now)
        repo.lock(s, machine_id)
        stop_id = at.stop.id if at.stop else None
        found = (repo.ticket_by_client(s, machine_id, body.client_id)
                 or repo.open_ticket(s, machine_id, stop_id=stop_id, fault_code=at.fault_code, kinds=("work_order",)))
        if found is None:
            routing.config(s, at.machine.plant_id)                  # a plant with no teams yet gets the defaults
            tid = tickets.create(
                s, at.machine.plant_id, title=f"Help needed, {_what(at.machine.name, at.fault_code, at.reason_text)}"[:200],
                by=by, owner=by, priority="high", machine_id=machine_id, line_id=at.machine.line_id,
                fault_code=at.fault_code,
                source={"kind": "stop" if stop_id else "machine", "id": str(stop_id or machine_id),
                        "client_id": body.client_id})["id"]
            ticket = routing.route_ticket(s, tid, by)
        else:
            tid, ticket = found.id, tickets.get(s, found.id)
    routed = ticket.get("routing") or {}
    target = routed.get("target")
    return MapTicketOut(ticket_id=tid, ticket_number=ticket["number"], href=f"/tickets/{tid}",
                     team=ticket.get("team") or None, person=target[1] if target else None)


__all__ = ["router"]
