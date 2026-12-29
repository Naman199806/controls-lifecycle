"""Incident timeline: one shared troubleshooting record per breakdown, live (brief 88).

GET   /incidents                              list (status, machine, line), newest first, cursor paged
GET   /incidents/prefill                      prefilled form: machine, fault code, start from a live fault (brief 86),
                                              a downtime event (brief 75) or a troubleshoot answer, plus "Seen before"
POST  /incidents                              open an incident
GET   /incidents/search?q=                    full-text search over resolved incidents
GET   /incidents/actions/open                 open action items (dashboard, machine page)
GET   /incidents/{id}                         the live view: timeline, durations, downtime, people, parts, handover,
                                              actions, current summary, close blockers. Polled every 10 s.
POST  /incidents/{id}/events                  log one event (server time; backdating needs a reason)
POST  /incidents/{id}/status                  monitoring / resolve (needs what fixed it) / reopen / close
POST  /incidents/{id}/summary/generate        AI summary, every line cites event ids (ai:use)
PUT   /incidents/{id}/summary                 a person's edit (every version is kept)
GET   /incidents/{id}/summary/versions        all summary versions
POST  /incidents/{id}/photos                  a photo from the phone (multipart: file, caption) -> photo event
GET   /incidents/{id}/photos/{event_id}       the photo itself (tenant-scoped document store)
GET   /incidents/{id}/similar                 "Seen before": resolved incidents like this one
GET   /incidents/{id}/actions                 action items of the incident
POST  /incidents/{id}/actions                 add an item (from an event or a confirmed AI suggestion)
PATCH /incident-actions/{id}                  status, owner, due date, title
POST  /incident-actions/{id}/work-order       the item becomes a work order in this app

Fixed rules decide (store.incidents): resolve needs "what fixed it", close needs every containment item done or
deferred with a reason. The AI only summarises and suggests items; a person confirms each. Read-only toward the
plant: nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timezone
from typing import Any, Literal, Optional, Sequence
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from ..core.people import require_members
from ..db import tenant_db
from ..deps import read_upload, require

router = APIRouter(tags=["incidents"])
log = logging.getLogger("api.incidents")

REFRESH_SECONDS = 10
PHOTO_MAX_BYTES = 10 * 1024 * 1024
PERSON_LABEL = "Edited by a person"

Status = Literal["open", "monitoring", "resolved", "closed"]
EventKind = Literal["note", "observation", "action", "check", "part_used", "handover", "status_change", "measurement",
                    "photo", "ai_suggestion"]
UserKind = Literal["note", "observation", "action", "check", "part_used", "handover", "measurement", "photo",
                   "ai_suggestion"]
Result = Literal["worked", "did_not_work", "partial"]
ActionKind = Literal["containment", "corrective", "preventive"]
ActionStatus = Literal["open", "done", "cancelled"]
SummaryStatus = Literal["ok", "not_configured", "failed", "no_events", "skipped"]

KIND_LABELS = {"note": "Note", "observation": "Observed", "action": "Tried", "check": "Checked",
               "part_used": "Part used", "handover": "Handover", "status_change": "Status", "measurement": "Measurement",
               "photo": "Photo", "ai_suggestion": "AI suggestion"}


# ---- schemas ------------------------------------------------------------------------------

class Links(BaseModel):
    machine: Optional[str] = None
    fault_code: Optional[str] = Field(default=None, description="Fault-code page / troubleshoot for this code")
    downtime: Optional[str] = None


class IncidentOut(BaseModel):
    id: UUID
    title: str
    status: Status
    severity: int = Field(ge=1, le=4)
    severity_label: str
    fault_code: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    line_id: Optional[UUID]
    line_name: Optional[str]
    started_at: datetime
    resolved_at: Optional[datetime]
    closed_at: Optional[datetime]
    downtime_event_id: Optional[UUID]
    opened_by: Optional[UUID]
    owner_id: Optional[UUID]
    summary: Optional[str]
    fix_text: Optional[str] = Field(description="What fixed it, entered by a person at resolve")
    created_at: datetime
    updated_at: datetime
    href: str
    links: Links


class IncidentPage(BaseModel):
    items: list[IncidentOut]
    next_cursor: Optional[str] = None


class EventOut(BaseModel):
    id: UUID
    ts: datetime
    kind: EventKind
    kind_label: str
    text: str
    result: Optional[Result]
    data: dict[str, Any]
    author_id: Optional[UUID]
    author_name: Optional[str]
    mine: bool
    backdated: bool
    backdate_reason: Optional[str]
    corrects: Optional[UUID]
    superseded_by: Optional[UUID]
    gap_seconds: Optional[int] = Field(default=None, description="Seconds since the previous event")
    created_at: datetime


class ActionOut(BaseModel):
    id: UUID
    incident_id: UUID
    incident_title: str
    incident_href: str
    machine_id: Optional[UUID]
    kind: ActionKind
    title: str
    owner_id: Optional[UUID]
    due_on: Optional[date]
    status: ActionStatus
    source_event_id: Optional[UUID]
    deferred_reason: Optional[str]
    work_order_id: Optional[UUID]
    work_order_external_id: Optional[str]
    created_at: datetime
    done_at: Optional[datetime]


class ActionPage(BaseModel):
    items: list[ActionOut]


class SummaryOut(BaseModel):
    id: UUID
    origin: Literal["ai", "person"]
    label: str
    text: str
    body: dict[str, Any]
    model: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime


class SummaryPage(BaseModel):
    items: list[SummaryOut]


class PartOut(BaseModel):
    catalog: str
    series: Optional[str] = None
    qty: int
    manufacturer: Optional[str] = None
    event_id: UUID
    lifecycle_status: Optional[str] = Field(description="Latest catalog lifecycle status, with its source")
    lifecycle_source: Optional[str]
    on_shelf: int = Field(description="Quantity in this plant's storerooms")


class PersonOut(BaseModel):
    user_id: UUID
    name: Optional[str]
    is_you: bool


class IncidentView(IncidentOut):
    events: list[EventOut]
    actions: list[ActionOut]
    current_summary: Optional[SummaryOut]
    handover: Optional[EventOut] = Field(description="The latest handover, shown as a card at the top")
    parts: list[PartOut]
    people: list[PersonOut]
    tries: dict[str, int]
    downtime_seconds: int = Field(description="Started -> resolved, or until now while open")
    close_blockers: list[UUID] = Field(description="Open containment items, not deferred: they block closing")
    as_of: datetime
    refresh_seconds: int


class SimilarOut(BaseModel):
    incident: IncidentOut
    score: float
    reasons: list[str]


class SimilarPage(BaseModel):
    items: list[SimilarOut]


class PrefillOut(BaseModel):
    title: str
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    line_id: Optional[UUID]
    fault_code: Optional[str]
    started_at: datetime
    severity: int
    downtime_event_id: Optional[UUID]
    source: Literal["blank", "machine", "live", "downtime", "troubleshoot"]
    live_state: Optional[str]
    seen_before: list[SimilarOut]


class IncidentIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    machine_id: Optional[UUID] = None
    severity: int = Field(default=2, ge=1, le=4)
    fault_code: Optional[str] = Field(default=None, max_length=40)
    started_at: Optional[datetime] = None
    downtime_event_id: Optional[UUID] = None


class EventIn(BaseModel):
    kind: UserKind
    text: str = Field(default="", max_length=4000)
    result: Optional[Result] = None
    data: dict[str, Any] = Field(default_factory=dict)
    ts: Optional[datetime] = Field(default=None, description="Omit for server time; earlier needs backdate_reason")
    backdate_reason: Optional[str] = Field(default=None, max_length=500)
    corrects: Optional[UUID] = Field(default=None, description="The event this one corrects (events never change)")
    author_name: Optional[str] = Field(default=None, max_length=120, description="Display name shown on the event")


class DeferIn(BaseModel):
    action_id: UUID
    reason: str = Field(min_length=1, max_length=500)


class StatusIn(BaseModel):
    status: Status
    note: Optional[str] = Field(default=None, max_length=4000)
    fix_text: Optional[str] = Field(default=None, max_length=2000, description="Required to resolve")
    defer: list[DeferIn] = Field(default_factory=list, description="Containment items deferred at close")


class StatusOut(BaseModel):
    incident: IncidentOut
    summary_status: SummaryStatus


class SummaryEditIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


class GenerateOut(BaseModel):
    ai_status: SummaryStatus
    message: Optional[str]
    summary: Optional[SummaryOut]


class ActionIn(BaseModel):
    kind: ActionKind
    title: str = Field(min_length=1, max_length=300)
    owner_id: Optional[UUID] = None
    due_on: Optional[date] = None
    source_event_id: Optional[UUID] = None


class ActionPatch(BaseModel):
    status: Optional[ActionStatus] = None
    owner_id: Optional[UUID] = None
    due_on: Optional[date] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)


# ---- mapping ------------------------------------------------------------------------------

def _repo():
    from store import incidents  # not re-exported by store/__init__ yet (see PR notes)

    return incidents


def _links(i: Any) -> Links:
    mid = i.machine_id
    return Links(
        machine=f"/machines/{mid}" if mid else None,
        fault_code=f"/machines/{mid}/troubleshoot?code={quote(i.fault_code)}" if mid and i.fault_code else None,
        downtime=f"/lines/{i.line_id}/kpis" if i.downtime_event_id and i.line_id else None)


def incident_out(i: Any) -> IncidentOut:
    labels = _repo().SEVERITY_LABELS
    return IncidentOut(
        id=i.id, title=i.title, status=i.status, severity=i.severity, severity_label=labels[i.severity],
        fault_code=i.fault_code, machine_id=i.machine_id, machine_name=i.machine_name, line_id=i.line_id,
        line_name=i.line_name, started_at=i.started_at, resolved_at=i.resolved_at, closed_at=i.closed_at,
        downtime_event_id=i.downtime_event_id, opened_by=i.opened_by, owner_id=i.owner_id, summary=i.summary,
        fix_text=i.fix_text, created_at=i.created_at, updated_at=i.updated_at, href=f"/incidents/{i.id}",
        links=_links(i))


def event_out(e: Any, principal: Any, gap: Optional[int] = None) -> EventOut:
    data = dict(e.data)
    return EventOut(
        id=e.id, ts=e.ts, kind=e.kind, kind_label=KIND_LABELS.get(e.kind, e.kind), text=e.text, result=e.result,
        data=data, author_id=e.author_id, author_name=data.get("author_name"),
        mine=e.author_id is not None and str(e.author_id) == str(principal.user_id), backdated=e.backdated,
        backdate_reason=e.backdate_reason, corrects=e.corrects, superseded_by=e.superseded_by, gap_seconds=gap,
        created_at=e.created_at)


def action_out(a: Any) -> ActionOut:
    return ActionOut(
        id=a.id, incident_id=a.incident_id, incident_title=a.incident_title, incident_href=f"/incidents/{a.incident_id}",
        machine_id=a.machine_id, kind=a.kind, title=a.title, owner_id=a.owner_id, due_on=a.due_on, status=a.status,
        source_event_id=a.source_event_id, deferred_reason=a.deferred_reason, work_order_id=a.work_order_id,
        work_order_external_id=a.work_order_external_id, created_at=a.created_at, done_at=a.done_at)


def summary_out(v: Any) -> SummaryOut:
    from ai.features.incident_summary import LABEL

    return SummaryOut(id=v.id, origin=v.origin, label=LABEL if v.origin == "ai" else PERSON_LABEL, text=v.text,
                      body=v.body, model=v.model, created_by=v.created_by, created_at=v.created_at)


def similar_out(x: Any) -> SimilarOut:
    return SimilarOut(incident=incident_out(x.incident), score=x.score, reasons=list(x.reasons))


def _people(events: Sequence[Any], ids: Sequence[UUID], principal: Any) -> list[PersonOut]:
    names: dict[UUID, str] = {}
    for e in events:
        if e.author_id is not None and e.data.get("author_name"):
            names[e.author_id] = e.data["author_name"]
    return [PersonOut(user_id=u, name=names.get(u), is_you=str(u) == str(principal.user_id)) for u in ids]


def _kinds(raw: Optional[str]) -> Optional[list[str]]:
    if not raw:
        return None
    got = [k.strip() for k in raw.split(",") if k.strip()]
    bad = [k for k in got if k not in KIND_LABELS]
    if bad:
        raise HTTPException(422, f"Unknown event kind: {', '.join(bad)}")
    return got


# ---- AI summary -----------------------------------------------------------------------------

def get_incident_llm():
    """The provider, or None when none is configured (no AI summary then; people can still write one)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.incident_summary import FEATURE

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def _detail(e: Any) -> str:
    d = e.data
    if e.kind == "measurement":
        return f"{d.get('value')} {d.get('unit') or ''}".strip()
    if e.kind == "part_used":
        series = f"/{d['series']}" if d.get("series") else ""
        return f"{d.get('catalog')}{series} x{d.get('qty', 1)}"
    if e.kind == "handover":
        return f"from {d.get('from')} to {d.get('to')}"
    if e.kind == "photo":
        return "photo attached"
    return ""


def generate_summary(principal: Any, incident_id: UUID, llm: Any) -> GenerateOut:
    """Read the timeline, ask the model (outside the transaction), keep the cited result as a new version."""
    from ai.features.incident_summary import IncidentContext, TimelineEvent, summarize

    repo = _repo()
    with tenant_db(principal) as s:
        i = repo.get(s, incident_id)
        events = repo.list_events(s, incident_id)
    ctx = IncidentContext(
        title=i.title, machine=" ".join(x for x in (i.machine_name, i.machine_oem, i.machine_model) if x) or None,
        fault_code=i.fault_code, status=i.status, severity=i.severity, started_at=i.started_at, fix_text=i.fix_text,
        events=tuple(TimelineEvent(id=str(e.id), ts=e.ts, kind=e.kind, text=e.text, result=e.result,
                                   detail=_detail(e), author=e.data.get("author_name"),
                                   corrected=e.superseded_by is not None) for e in events))
    started = time.monotonic()
    r = summarize(llm, ctx)
    _log_usage(principal, r.model, r.usage, int((time.monotonic() - started) * 1000))
    if r.ai_status != "ok":
        return GenerateOut(ai_status=r.ai_status, message=r.message, summary=None)
    with tenant_db(principal) as s:
        v = repo.save_summary(s, incident_id, text=r.text(), body=r.body(), origin="ai", model=r.model)
    return GenerateOut(ai_status="ok", message=None, summary=summary_out(v))


# ---- routes: collection ---------------------------------------------------------------------

@router.get("/incidents", response_model=IncidentPage)
def list_incidents(status: Optional[str] = Query(default=None, description="Comma-separated statuses"),
                   machine_id: Optional[UUID] = None, line_id: Optional[UUID] = None, cursor: Optional[str] = None,
                   limit: int = Query(default=50, ge=1, le=200),
                   principal=Depends(require("plant:read"))) -> IncidentPage:
    wanted = [x.strip() for x in status.split(",") if x.strip()] if status else None
    with tenant_db(principal) as s:
        page = _repo().list_incidents(s, status=wanted, machine_id=machine_id, line_id=line_id, cursor=cursor,
                                      limit=limit)
    return IncidentPage(items=[incident_out(i) for i in page.items], next_cursor=page.next_cursor)


@router.get("/incidents/prefill", response_model=PrefillOut)
def prefill_incident(machine_id: Optional[UUID] = None, downtime_event_id: Optional[UUID] = None,
                     fault_code: Optional[str] = Query(default=None, max_length=40),
                     source: Optional[Literal["machine", "live", "downtime", "troubleshoot"]] = None,
                     principal=Depends(require("plant:read"))) -> PrefillOut:
    import store

    repo = _repo()
    now = datetime.now(timezone.utc)
    title, started, code, origin, live_state = "", now, None, "blank", None
    machine = None
    with tenant_db(principal) as s:
        if downtime_event_id is not None:
            dt = repo.downtime_event(s, downtime_event_id)
            machine_id = machine_id or dt.machine_id
            started, code, origin = dt.started_at, dt.reason_code, "downtime"
            what = dt.reason_text or dt.reason_code or "unplanned stop"
            title = what
        if machine_id is not None:
            machine = store.machines.get(s, machine_id)
            if origin == "blank":
                origin = source if source in ("machine", "troubleshoot") else "machine"
                state = store.live.machine_states(s, [machine_id]).get(machine_id)
                if state is not None:
                    live_state = state.state
                    if state.state in ("faulted", "stopped"):
                        origin = "live"
                        started = state.since or now
                        code = state.reason_code
                        title = f"{machine.name} {state.state}: {state.reason_text or state.reason_code or 'no reason'}"
            if origin != "live":
                title = f"{machine.name}: {title}" if title else f"{machine.name} breakdown"
        code = repo.normalize_fault_code(fault_code or code)
        if code and not title.endswith(code) and origin in ("machine", "troubleshoot"):
            title = f"{title} ({code})"
        seen = repo.list_similar(s, machine_id, code, title, 5) if (machine_id or code) else []
    return PrefillOut(title=title, machine_id=machine_id, machine_name=machine.name if machine else None,
                      line_id=machine.line_id if machine else None, fault_code=code, started_at=started, severity=2,
                      downtime_event_id=downtime_event_id, source=origin, live_state=live_state,
                      seen_before=[similar_out(x) for x in seen])


@router.post("/incidents", response_model=IncidentOut, status_code=201)
def open_incident(body: IncidentIn, principal=Depends(require("plant:write"))) -> IncidentOut:
    repo = _repo()
    with tenant_db(principal) as s:
        i = repo.create(s, repo.IncidentIn(title=body.title, machine_id=body.machine_id, severity=body.severity,
                                           fault_code=body.fault_code, started_at=body.started_at,
                                           downtime_event_id=body.downtime_event_id))
    return incident_out(i)


@router.get("/incidents/search", response_model=SimilarPage)
def search_incidents(q: str = Query(min_length=1, max_length=300), limit: int = Query(default=10, ge=1, le=20),
                     principal=Depends(require("plant:read"))) -> SimilarPage:
    with tenant_db(principal) as s:
        got = _repo().search_resolved(s, q, limit)
    return SimilarPage(items=[similar_out(x) for x in got])


@router.get("/incidents/actions/open", response_model=ActionPage)
def open_action_items(machine_id: Optional[UUID] = None, limit: int = Query(default=50, ge=1, le=200),
                      principal=Depends(require("plant:read"))) -> ActionPage:
    with tenant_db(principal) as s:
        got = _repo().open_actions(s, machine_id=machine_id, limit=limit)
    return ActionPage(items=[action_out(a) for a in got])


# ---- routes: one incident --------------------------------------------------------------------

@router.get("/incidents/{incident_id}", response_model=IncidentView)
def incident_view(incident_id: UUID, kinds: Optional[str] = Query(default=None, description="Comma-separated kinds"),
                  principal=Depends(require("plant:read"))) -> IncidentView:
    repo = _repo()
    wanted = _kinds(kinds)
    with tenant_db(principal) as s:
        i = repo.get(s, incident_id)
        events = repo.list_events(s, incident_id)
        actions = repo.list_actions(s, incident_id)
        versions = repo.list_summaries(s, incident_id)
        now = datetime.now(timezone.utc)
        facts = repo.timeline_facts(i, events, now=now)
        status = repo.part_status(s, [p.get("catalog") for p in facts.parts])
    parts = [PartOut(catalog=p["catalog"], series=p.get("series"), qty=int(p.get("qty", 1)),
                     manufacturer=p.get("manufacturer"), event_id=UUID(p["event_id"]),
                     lifecycle_status=status[p["catalog"]].lifecycle_status if p["catalog"] in status else None,
                     lifecycle_source=status[p["catalog"]].lifecycle_source if p["catalog"] in status else None,
                     on_shelf=status[p["catalog"]].on_shelf if p["catalog"] in status else 0) for p in facts.parts]
    shown = [e for e in events if not wanted or e.kind in wanted]
    blockers = [a.id for a in actions if a.kind == "containment" and a.status == "open" and not a.deferred_reason]
    return IncidentView(
        **incident_out(i).model_dump(),
        events=[event_out(e, principal, facts.gaps.get(e.id)) for e in shown],
        actions=[action_out(a) for a in actions],
        current_summary=summary_out(versions[-1]) if versions else None,
        handover=event_out(facts.handover, principal) if facts.handover else None,
        parts=parts, people=_people(events, facts.people, principal), tries=facts.tries,
        downtime_seconds=facts.downtime_seconds, close_blockers=blockers, as_of=now,
        refresh_seconds=REFRESH_SECONDS)


@router.post("/incidents/{incident_id}/events", response_model=EventOut, status_code=201)
def log_event(incident_id: UUID, body: EventIn, principal=Depends(require("plant:write"))) -> EventOut:
    repo = _repo()
    data = dict(body.data)
    if body.author_name and body.author_name.strip():
        data["author_name"] = body.author_name.strip()
    with tenant_db(principal) as s:
        if body.kind == "handover" and data.get("to_user_id"):       # it makes this person the incident's owner
            try:
                require_members(s, [UUID(str(data["to_user_id"]))])
            except ValueError:
                pass                                                 # no id at all: the store says what is wrong with it
        e = repo.add_event(s, incident_id, repo.EventIn(kind=body.kind, text=body.text, result=body.result, data=data,
                                                        ts=body.ts, backdate_reason=body.backdate_reason,
                                                        corrects=body.corrects))
    return event_out(e, principal)


@router.post("/incidents/{incident_id}/status", response_model=StatusOut)
def change_status(incident_id: UUID, body: StatusIn, principal=Depends(require("plant:write")),
                  llm=Depends(get_incident_llm)) -> StatusOut:
    repo = _repo()
    with tenant_db(principal) as s:
        i = repo.set_status(s, incident_id, body.status, note=body.note, fix_text=body.fix_text,
                            defer={d.action_id: d.reason for d in body.defer})
    summary_status: SummaryStatus = "skipped"
    if body.status == "resolved" and principal.has_scope("ai:use"):
        try:                         # regenerate at resolve; a failure never undoes the resolve
            summary_status = generate_summary(principal, incident_id, llm).ai_status
        except Exception as exc:  # noqa: BLE001
            log.warning("incident_summary_at_resolve_failed", extra={"error_class": type(exc).__name__})
            summary_status = "failed"
        with tenant_db(principal) as s:
            i = repo.get(s, incident_id)
    return StatusOut(incident=incident_out(i), summary_status=summary_status)


@router.post("/incidents/{incident_id}/summary/generate", response_model=GenerateOut)
def generate_incident_summary(incident_id: UUID, principal=Depends(require("ai:use")),
                              llm=Depends(get_incident_llm)) -> GenerateOut:
    for scope in ("plant:read", "plant:write"):      # reads the timeline, writes a summary version
        if not principal.has_scope(scope):
            raise HTTPException(403, f"Missing scope: {scope}")
    return generate_summary(principal, incident_id, llm)


@router.put("/incidents/{incident_id}/summary", response_model=SummaryOut)
def edit_incident_summary(incident_id: UUID, body: SummaryEditIn,
                          principal=Depends(require("plant:write"))) -> SummaryOut:
    with tenant_db(principal) as s:
        v = _repo().save_summary(s, incident_id, text=body.text, body={}, origin="person")
    return summary_out(v)


@router.get("/incidents/{incident_id}/summary/versions", response_model=SummaryPage)
def summary_versions(incident_id: UUID, principal=Depends(require("plant:read"))) -> SummaryPage:
    with tenant_db(principal) as s:
        got = _repo().list_summaries(s, incident_id)
    return SummaryPage(items=[summary_out(v) for v in got])


@router.get("/incidents/{incident_id}/similar", response_model=SimilarPage)
def similar_incidents(incident_id: UUID, limit: int = Query(default=5, ge=1, le=20),
                      principal=Depends(require("plant:read"))) -> SimilarPage:
    repo = _repo()
    with tenant_db(principal) as s:
        i = repo.get(s, incident_id)
        text_ = " ".join(x for x in (i.title, i.summary or "") if x)
        got = repo.list_similar(s, i.machine_id, i.fault_code, text_, limit, exclude_id=i.id)
    return SimilarPage(items=[similar_out(x) for x in got])


@router.get("/incidents/{incident_id}/actions", response_model=ActionPage)
def incident_actions(incident_id: UUID, principal=Depends(require("plant:read"))) -> ActionPage:
    with tenant_db(principal) as s:
        got = _repo().list_actions(s, incident_id)
    return ActionPage(items=[action_out(a) for a in got])


@router.post("/incidents/{incident_id}/actions", response_model=ActionOut, status_code=201)
def add_incident_action(incident_id: UUID, body: ActionIn, principal=Depends(require("plant:write"))) -> ActionOut:
    repo = _repo()
    with tenant_db(principal) as s:
        repo.get(s, incident_id)
        require_members(s, [body.owner_id])
        a = repo.add_action(s, incident_id, repo.ActionIn(kind=body.kind, title=body.title, owner_id=body.owner_id,
                                                          due_on=body.due_on, source_event_id=body.source_event_id))
    return action_out(a)


@router.patch("/incident-actions/{action_id}", response_model=ActionOut)
def update_incident_action(action_id: UUID, body: ActionPatch, principal=Depends(require("plant:write"))) -> ActionOut:
    repo = _repo()
    fields = body.model_dump(exclude_unset=True)
    with tenant_db(principal) as s:
        if fields.get("owner_id") is not None:
            require_members(s, [fields["owner_id"]], keep=[repo.get_action(s, action_id).owner_id])
        a = repo.update_action(s, action_id, **fields)
    return action_out(a)


@router.post("/incident-actions/{action_id}/work-order", response_model=ActionOut)
def incident_action_work_order(action_id: UUID,
                               principal=Depends(require("plant:write"))) -> ActionOut:
    with tenant_db(principal) as s:
        a = _repo().action_work_order(s, action_id)
    return action_out(a)


def _image_type(data: bytes) -> Optional[str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.post("/incidents/{incident_id}/photos", response_model=EventOut, status_code=201)
async def add_incident_photo(incident_id: UUID, request: Request,
                             principal=Depends(require("plant:write"))) -> EventOut:
    """A photo from the floor: PNG, JPEG or WebP up to 10 MB, kept in the document store, logged as an event."""
    from jobqueue import get_documents

    _, data, fields = await read_upload(request, PHOTO_MAX_BYTES, fields=("caption", "author_name"))
    media = _image_type(data)
    if media is None:
        raise HTTPException(422, "The photo must be a PNG, JPEG or WebP image")
    repo = _repo()

    def save() -> Any:
        with tenant_db(principal) as s:
            repo.get(s, incident_id)                     # 404 before storing anything for another tenant
        ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}[media]
        ref = f"incident-photo-{uuid4().hex}{ext}"
        get_documents().put(ref, str(principal.tenant_id), data)
        payload: dict[str, Any] = {"photo_ref": ref, "media_type": media}
        if (fields.get("author_name") or "").strip():
            payload["author_name"] = fields["author_name"].strip()[:120]
        with tenant_db(principal) as s:
            return repo.add_event(s, incident_id, repo.EventIn(kind="photo", text=(fields.get("caption") or "")[:4000],
                                                               data=payload))

    return event_out(await run_in_threadpool(save), principal)


@router.get("/incidents/{incident_id}/photos/{event_id}")
def incident_photo(incident_id: UUID, event_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    from jobqueue import get_documents

    with tenant_db(principal) as s:
        e = _repo().get_event(s, event_id)
    ref = e.data.get("photo_ref")
    if e.incident_id != incident_id or e.kind != "photo" or not ref:
        raise HTTPException(404, "Photo not found")
    try:
        data = get_documents().get(ref, str(principal.tenant_id))
    except Exception:  # noqa: BLE001 - missing in storage: the event stays, the bytes are gone
        raise HTTPException(404, "Photo not found") from None
    return Response(content=data, media_type=e.data.get("media_type") or "application/octet-stream",
                    headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


__all__ = ["KIND_LABELS", "REFRESH_SECONDS", "GenerateOut", "IncidentOut", "IncidentView", "action_out",
           "event_out", "generate_summary", "get_incident_llm", "incident_out", "router", "similar_out",
           "summary_out"]
