"""Incident timeline repository (brief 88): one shared troubleshooting record per breakdown.

An ``incident`` is one breakdown of one machine. Its ``incident_event`` rows are the timeline: every check,
try, result, part, measurement, photo and handover, with the server's time (a person may backdate an event,
with a reason, and it shows as backdated). Events are append-only (a trigger refuses UPDATE and direct
DELETE): a correction is a new event whose ``corrects`` names the old one. ``incident_action`` rows are the
containment / corrective / preventive items; ``incident_summary`` keeps every summary version.

Fixed rules, no AI: resolving needs "what fixed it"; closing needs every containment item done, cancelled or
explicitly deferred with a reason. On resolve the incident's text (title, fault code, fix, summary, events)
is indexed with Postgres full-text, and ``list_similar`` / ``search_resolved`` read it ("Seen before").

Contract shared with brief 89 (it reads through these functions only): ``get``, ``list_events``,
``list_actions``, ``list_similar``, ``search_resolved``. Read-only toward the plant: an action can become a
work order in this app's own ``work_order`` table; nothing is written to a CMMS, MES or PLC.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from parser import normalize_catalog_number

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

STATUSES = ("open", "monitoring", "resolved", "closed")
OPEN_STATUSES = ("open", "monitoring")
KNOWLEDGE_STATUSES = ("resolved", "closed")
TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"monitoring", "resolved"}),
    "monitoring": frozenset({"open", "resolved"}),
    "resolved": frozenset({"open", "closed"}),
    "closed": frozenset(),
}
SEVERITIES = (1, 2, 3, 4)
SEVERITY_LABELS = {1: "Line down", 2: "Machine down", 3: "Degraded", 4: "Minor"}
EVENT_KINDS = ("note", "observation", "action", "check", "part_used", "handover", "status_change", "measurement",
               "photo", "ai_suggestion")
USER_KINDS = tuple(k for k in EVENT_KINDS if k != "status_change")       # status changes come from set_status
TEXT_REQUIRED = frozenset({"note", "observation", "action", "check", "handover", "ai_suggestion"})
RESULT_KINDS = frozenset({"action", "check"})
RESULTS = ("worked", "did_not_work", "partial")
ACTION_KINDS = ("containment", "corrective", "preventive")
ACTION_STATUSES = ("open", "done", "cancelled")
SUMMARY_ORIGINS = ("ai", "person")
WORK_ORDER_FORMAT = "incident"

BACKDATE_GRACE = timedelta(minutes=2)          # a phone clock a little off is not "backdating"
MAX_TITLE = 200
MAX_TEXT = 4000
MAX_FIX = 2000
MAX_REASON = 500
MAX_NAME = 120
MAX_DATA_JSON = 4000
MAX_SUMMARY = 8000
MAX_SEARCH_TEXT = 20000
MAX_EVENTS = 2000
MAX_ACTIONS = 200
MAX_SUMMARIES = 100
MAX_SIMILAR = 20
MAX_QUERY_WORDS = 12


# ---- types ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class IncidentIn:
    title: str
    machine_id: Optional[UUID] = None
    severity: int = 2
    fault_code: Optional[str] = None
    started_at: Optional[datetime] = None          # default: the downtime event's start, else now
    downtime_event_id: Optional[UUID] = None
    owner_id: Optional[UUID] = None                # default: the person opening it


@dataclass(frozen=True)
class Incident:
    id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    machine_oem: Optional[str]
    machine_model: Optional[str]
    line_id: Optional[UUID]
    line_name: Optional[str]
    title: str
    status: str
    severity: int
    fault_code: Optional[str]
    started_at: datetime
    resolved_at: Optional[datetime]
    closed_at: Optional[datetime]
    downtime_event_id: Optional[UUID]
    opened_by: Optional[UUID]
    owner_id: Optional[UUID]
    summary: Optional[str]
    fix_text: Optional[str]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class EventIn:
    kind: str
    text: str = ""
    result: Optional[str] = None
    data: Mapping[str, Any] = field(default_factory=dict)
    ts: Optional[datetime] = None                  # None: server time
    backdate_reason: Optional[str] = None
    corrects: Optional[UUID] = None


@dataclass(frozen=True)
class Event:
    id: UUID
    incident_id: UUID
    ts: datetime
    author_id: Optional[UUID]
    kind: str
    text: str
    result: Optional[str]
    data: dict[str, Any]
    corrects: Optional[UUID]
    backdate_reason: Optional[str]
    backdated: bool
    created_at: datetime
    superseded_by: Optional[UUID] = None           # a later event corrects this one


@dataclass(frozen=True)
class ActionIn:
    kind: str
    title: str
    owner_id: Optional[UUID] = None
    due_on: Optional[date] = None
    source_event_id: Optional[UUID] = None


@dataclass(frozen=True)
class Action:
    id: UUID
    incident_id: UUID
    incident_title: str
    machine_id: Optional[UUID]
    kind: str
    title: str
    owner_id: Optional[UUID]
    due_on: Optional[date]
    status: str
    source_event_id: Optional[UUID]
    deferred_reason: Optional[str]
    work_order_id: Optional[UUID]
    work_order_external_id: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime
    done_at: Optional[datetime]


@dataclass(frozen=True)
class Summary:
    id: UUID
    incident_id: UUID
    origin: str
    text: str
    body: dict[str, Any]
    model: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime


@dataclass(frozen=True)
class Similar:
    incident: Incident
    score: float
    reasons: list[str]


@dataclass(frozen=True)
class DowntimeRef:
    id: UUID
    machine_id: Optional[UUID]
    line_id: Optional[UUID]
    started_at: datetime
    ended_at: datetime
    reason_code: Optional[str]
    reason_text: Optional[str]


@dataclass(frozen=True)
class PartStatus:
    catalog: str
    lifecycle_status: Optional[str]
    lifecycle_source: Optional[str]
    on_shelf: int


@dataclass(frozen=True)
class TimelineFacts:
    downtime_seconds: int                          # started_at -> resolved_at (or now while open)
    gaps: dict[UUID, int]                          # event id -> seconds since the previous event
    people: list[UUID]                             # authors, first appearance first
    parts: list[dict[str, Any]]                    # part_used data, in order (corrected ones left out)
    tries: dict[str, int]                          # result counts over tries and checks
    handover: Optional[Event]                      # the latest handover, for the card at the top


class _Unset:
    pass


UNSET: Any = _Unset()


# ---- helpers -------------------------------------------------------------------------------

def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _text(v: Optional[str], name: str, limit: int, *, required: bool = False) -> Optional[str]:
    t = (v or "").strip()
    if not t:
        if required:
            raise _bad(name, f"{name} is required")
        return None
    if len(t) > limit:
        raise _bad(name, f"{name} must be at most {limit} characters")
    return t


def _aware(ts: datetime, name: str) -> datetime:
    if not isinstance(ts, datetime) or ts.tzinfo is None:
        raise _bad(name, f"{name} must be a timestamp with a time zone")
    return ts.astimezone(timezone.utc)


def normalize_fault_code(code: Optional[str]) -> Optional[str]:
    """Trimmed, upper case, inner spaces collapsed ("f-231" -> "F-231"). Matching ignores punctuation."""
    t = " ".join((code or "").upper().split())
    if not t:
        return None
    if len(t) > 40:
        raise _bad("fault_code", "fault code must be at most 40 characters")
    return t


def _code_key(code: Optional[str]) -> Optional[str]:
    return re.sub(r"[^A-Z0-9]", "", code.upper()) or None if code else None


_I_COLS = ("i.id, i.machine_id, m.name as machine_name, m.oem as machine_oem, m.model as machine_model, i.line_id, "
           "l.name as line_name, i.title, i.status, i.severity, i.fault_code, i.started_at, i.resolved_at, "
           "i.closed_at, i.downtime_event_id, i.opened_by, i.owner_id, i.summary, i.fix_text, i.created_at, "
           "i.updated_at")
_I_FROM = "from incident i left join machine m on m.id = i.machine_id left join line l on l.id = i.line_id"


def _map(r: Any) -> Incident:
    return Incident(
        id=r.id, machine_id=r.machine_id, machine_name=r.machine_name, machine_oem=r.machine_oem,
        machine_model=r.machine_model, line_id=r.line_id, line_name=r.line_name, title=r.title, status=r.status,
        severity=int(r.severity), fault_code=r.fault_code, started_at=r.started_at, resolved_at=r.resolved_at,
        closed_at=r.closed_at, downtime_event_id=r.downtime_event_id, opened_by=r.opened_by, owner_id=r.owner_id,
        summary=r.summary, fix_text=r.fix_text, created_at=r.created_at, updated_at=r.updated_at)


_E_COLS = "id, incident_id, ts, author_id, kind, text, result, data, corrects, backdate_reason, created_at"


def _map_event(r: Any, superseded_by: Optional[UUID] = None) -> Event:
    return Event(id=r.id, incident_id=r.incident_id, ts=r.ts, author_id=r.author_id, kind=r.kind, text=r.text,
                 result=r.result, data=_json(r.data, {}), corrects=r.corrects, backdate_reason=r.backdate_reason,
                 backdated=r.backdate_reason is not None, created_at=r.created_at, superseded_by=superseded_by)


_A_COLS = ("a.id, a.incident_id, i.title as incident_title, i.machine_id, a.kind, a.title, a.owner_id, a.due_on, "
           "a.status, a.source_event_id, a.deferred_reason, a.work_order_id, w.external_id as work_order_external_id, "
           "a.created_by, a.created_at, a.done_at")
_A_FROM = ("from incident_action a join incident i on i.id = a.incident_id "
           "left join work_order w on w.id = a.work_order_id")


def _map_action(r: Any) -> Action:
    return Action(id=r.id, incident_id=r.incident_id, incident_title=r.incident_title, machine_id=r.machine_id,
                  kind=r.kind, title=r.title, owner_id=r.owner_id, due_on=r.due_on, status=r.status,
                  source_event_id=r.source_event_id, deferred_reason=r.deferred_reason, work_order_id=r.work_order_id,
                  work_order_external_id=r.work_order_external_id, created_by=r.created_by, created_at=r.created_at,
                  done_at=r.done_at)


def _touch(s: TenantSession, incident_id: UUID) -> None:
    execute(s, "update incident set updated_at = now() where id = :id", id=incident_id)


def _writable(s: TenantSession, incident_id: UUID) -> Incident:
    cur = get(s, incident_id)
    if cur.status == "closed":
        raise StoreInvalidTransition("a closed incident is read-only; reopen is not possible, open a new one",
                                     details={"status": cur.status})
    return cur


def _insert_event(s: TenantSession, incident_id: UUID, kind: str, text_: str, *, result: Optional[str] = None,
                  data: Optional[Mapping[str, Any]] = None, ts: Optional[datetime] = None,
                  backdate_reason: Optional[str] = None, corrects: Optional[UUID] = None) -> Event:
    eid = uuid7()
    r = one_or_none(
        s, f"insert into incident_event (id, tenant_id, incident_id, ts, author_id, kind, text, result, data, "
           f"corrects, backdate_reason) values (:id, :t, :i, coalesce(:ts, now()), :u, :k, :x, :r, "
           f"cast(:d as jsonb), :c, :b) returning {_E_COLS}",
        id=eid, t=s.tenant_id, i=incident_id, ts=ts, u=s.user_id, k=kind, x=text_, r=result,
        d=json.dumps(dict(data or {})), c=corrects, b=backdate_reason)
    return _map_event(r)


# ---- incidents -----------------------------------------------------------------------------

def downtime_event(s: TenantSession, downtime_event_id: UUID) -> DowntimeRef:
    """One MES downtime stop (brief 75), to open an incident prefilled from it."""
    r = one_or_none(s, "select id, machine_id, line_id, started_at, ended_at, reason_code, reason_text "
                       "from downtime_event where id = :id", id=downtime_event_id)
    if r is None:
        raise StoreNotFound(f"downtime_event {downtime_event_id} not found",
                            details={"table": "downtime_event", "id": str(downtime_event_id)})
    return DowntimeRef(id=r.id, machine_id=r.machine_id, line_id=r.line_id, started_at=r.started_at,
                       ended_at=r.ended_at, reason_code=r.reason_code, reason_text=r.reason_text)


def create(s: TenantSession, p: IncidentIn) -> Incident:
    """Open an incident (status open) and its first timeline event. Machine, start time and fault code may come
    from a downtime event; the line always comes from the machine."""
    title = _text(p.title, "title", MAX_TITLE, required=True)
    if p.severity not in SEVERITIES:
        raise _bad("severity", "severity must be 1 (line down) to 4 (minor)", allowed=list(SEVERITIES))
    machine_id, started, code = p.machine_id, p.started_at, normalize_fault_code(p.fault_code)
    if p.downtime_event_id is not None:
        dt = downtime_event(s, p.downtime_event_id)
        machine_id = machine_id or dt.machine_id
        started = started or dt.started_at
        code = code or normalize_fault_code(dt.reason_code)
    line_id = None
    if machine_id is not None:
        r = one_or_none(s, "select line_id from machine where id = :id", id=machine_id)
        if r is None:
            raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
        line_id = r.line_id
    started = _aware(started, "started_at") if started is not None else _now()
    if started > _now() + BACKDATE_GRACE:
        raise _bad("started_at", "an incident cannot start in the future")
    iid = uuid7()
    execute(s, "insert into incident (id, tenant_id, machine_id, line_id, title, severity, fault_code, started_at, "
               "downtime_event_id, opened_by, owner_id) values (:id, :t, :m, :l, :title, :sev, :fc, :st, :dt, :u, :o)",
            id=iid, t=s.tenant_id, m=machine_id, l=line_id, title=title, sev=p.severity, fc=code, st=started,
            dt=p.downtime_event_id, u=s.user_id, o=p.owner_id or s.user_id)
    _insert_event(s, iid, "status_change", "Incident opened", data={"from": None, "to": "open"})
    return get(s, iid)


def get(s: TenantSession, incident_id: UUID) -> Incident:
    r = one_or_none(s, f"select {_I_COLS} {_I_FROM} where i.id = :id", id=incident_id)
    if r is None:
        raise StoreNotFound(f"incident {incident_id} not found", details={"table": "incident", "id": str(incident_id)})
    return _map(r)


def list_incidents(s: TenantSession, *, status: Optional[Sequence[str] | str] = None,
                   machine_id: Optional[UUID] = None, line_id: Optional[UUID] = None, cursor: Optional[str] = None,
                   limit: Optional[int] = None) -> Page[Incident]:
    """Incidents newest first (UUIDv7 ids sort by creation), keyset paged."""
    n = clamp_limit(limit)
    where, params = [], {"_lim": n + 1}
    if status is not None:
        wanted = [status] if isinstance(status, str) else list(status)
        bad = [x for x in wanted if x not in STATUSES]
        if bad:
            raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
        where.append("i.status = any(:st)")
        params["st"] = wanted
    if machine_id is not None:
        where.append("i.machine_id = :m")
        params["m"] = machine_id
    if line_id is not None:
        where.append("i.line_id = :l")
        params["l"] = line_id
    key = decode_cursor("incident", cursor)
    if key is not None:
        where.append("i.id < :_before")
        params["_before"] = UUID(key[0])
    sql = f"select {_I_COLS} {_I_FROM}" + (" where " + " and ".join(where) if where else "")
    got = rows(s, sql + " order by i.id desc limit :_lim", **params)
    items = [_map(r) for r in got[:n]]
    nxt = encode_cursor("incident", [got[n - 1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


# ---- timeline ------------------------------------------------------------------------------

def _clean_data(kind: str, text_: Optional[str], data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise _bad("data", "data must be an object")
    out: dict[str, Any] = {}
    author = _text(data.get("author_name") if isinstance(data.get("author_name"), str) else None, "author_name",
                   MAX_NAME)
    if author:
        out["author_name"] = author
    if kind == "measurement":
        v = data.get("value")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e12:
            raise _bad("data.value", "a measurement needs a numeric value")
        out["value"] = v
        unit = data.get("unit")
        if unit is not None:
            out["unit"] = _text(unit if isinstance(unit, str) else None, "data.unit", 20)
            if out["unit"] is None:
                out.pop("unit")
    elif kind == "part_used":
        raw = data.get("catalog")
        if not isinstance(raw, str) or not raw.strip() or len(raw) > 80:
            raise _bad("data.catalog", "a part used needs its catalog number (1 to 80 characters)")
        base, series = normalize_catalog_number(raw)
        out.update(catalog=base, series=series, raw=raw.strip())
        qty = data.get("qty", 1)
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= 10000:
            raise _bad("data.qty", "quantity must be a whole number from 1 to 10000")
        out["qty"] = qty
        maker = data.get("manufacturer")
        if isinstance(maker, str) and maker.strip():
            out["manufacturer"] = _text(maker, "data.manufacturer", MAX_NAME)
    elif kind == "photo":
        ref = data.get("photo_ref")
        if not isinstance(ref, str) or not ref.strip() or len(ref) > 300:
            raise _bad("data.photo_ref", "a photo event needs its stored photo reference")
        out["photo_ref"] = ref.strip()
        media = data.get("media_type")
        if media in ("image/png", "image/jpeg", "image/webp"):
            out["media_type"] = media
    elif kind == "handover":
        for k in ("from", "to"):
            v = data.get(k)
            out[k] = _text(v if isinstance(v, str) else None, f"data.{k}", MAX_NAME, required=True)
        to_user = data.get("to_user_id")
        if to_user:
            try:
                out["to_user_id"] = str(UUID(str(to_user)))
            except ValueError:
                raise _bad("data.to_user_id", "to_user_id must be a user id") from None
    elif kind == "ai_suggestion":
        cites = data.get("cites", [])
        if not isinstance(cites, list) or len(cites) > 50:
            raise _bad("data.cites", "cites must be a list of event ids")
        out["cites"] = [str(c) for c in cites]
        if isinstance(data.get("model"), str):
            out["model"] = data["model"][:200]
    for k in ("troubleshoot_ref", "fault_code_id"):           # links to a troubleshoot answer / fault-code page
        v = data.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()[:300]
    if len(json.dumps(out)) > MAX_DATA_JSON:
        raise _bad("data", f"data must be at most {MAX_DATA_JSON} characters as JSON")
    return out


def add_event(s: TenantSession, incident_id: UUID, e: EventIn) -> Event:
    """Append one event. Server time unless ``ts`` is given; an earlier ``ts`` is backdating and needs a reason."""
    if e.kind not in USER_KINDS:
        raise _bad("kind", f"kind must be one of {list(USER_KINDS)}", allowed=list(USER_KINDS))
    text_ = _text(e.text, "text", MAX_TEXT, required=e.kind in TEXT_REQUIRED) or ""
    if e.result is not None:
        if e.kind not in RESULT_KINDS:
            raise _bad("result", "only a try (action) or a check has a result")
        if e.result not in RESULTS:
            raise _bad("result", f"result must be one of {list(RESULTS)}", allowed=list(RESULTS))
    data = _clean_data(e.kind, text_, e.data or {})
    ts, reason = None, _text(e.backdate_reason, "backdate_reason", MAX_REASON)
    if e.ts is not None:
        ts = _aware(e.ts, "ts")
        now = _now()
        if ts > now + BACKDATE_GRACE:
            raise _bad("ts", "an event cannot be in the future")
        if ts < now - BACKDATE_GRACE:
            if not reason:
                raise _bad("backdate_reason", "say why this event is backdated")
        else:
            ts, reason = None, None                            # within the grace: server time, not backdated
    else:
        reason = None
    cur = _writable(s, incident_id)
    if e.corrects is not None:
        old = one_or_none(s, "select incident_id, kind from incident_event where id = :id", id=e.corrects)
        if old is None or old.incident_id != cur.id:
            raise _bad("corrects", "an event can only correct another event of the same incident")
        if old.kind == "status_change":
            raise _bad("corrects", "a status change cannot be corrected; change the status again")
    ev = _insert_event(s, cur.id, e.kind, text_, result=e.result, data=data, ts=ts, backdate_reason=reason,
                       corrects=e.corrects)
    if e.kind == "handover" and data.get("to_user_id"):
        execute(s, "update incident set owner_id = :o where id = :id", o=UUID(data["to_user_id"]), id=cur.id)
    _touch(s, cur.id)
    return ev


def list_events(s: TenantSession, incident_id: UUID, *, kinds: Optional[Sequence[str]] = None) -> list[Event]:
    """The timeline in time order (ts, then id). Each corrected event names the event that corrects it."""
    get(s, incident_id)
    got = rows(s, f"select {_E_COLS} from incident_event where incident_id = :i order by ts, id limit :n",
               i=incident_id, n=MAX_EVENTS)
    fixed: dict[UUID, UUID] = {}
    for r in got:
        if r.corrects is not None:
            fixed[r.corrects] = r.id                         # the latest correction wins
    out = [_map_event(r, fixed.get(r.id)) for r in got]
    if kinds:
        out = [e for e in out if e.kind in set(kinds)]
    return out


def get_event(s: TenantSession, event_id: UUID) -> Event:
    r = one_or_none(s, f"select {_E_COLS} from incident_event where id = :id", id=event_id)
    if r is None:
        raise StoreNotFound(f"incident_event {event_id} not found",
                            details={"table": "incident_event", "id": str(event_id)})
    return _map_event(r)


def timeline_facts(incident: Incident, events: Sequence[Event], *, now: Optional[datetime] = None) -> TimelineFacts:
    """Pure: durations between events, total downtime, people, parts used, try results, latest handover."""
    now = now or _now()
    end = incident.resolved_at or incident.closed_at or now
    gaps: dict[UUID, int] = {}
    people: list[UUID] = []
    parts: list[dict[str, Any]] = []
    tries = {r: 0 for r in RESULTS}
    handover: Optional[Event] = None
    prev: Optional[datetime] = None
    for e in sorted(events, key=lambda x: (x.ts, str(x.id))):
        if prev is not None:
            gaps[e.id] = max(0, int((e.ts - prev).total_seconds()))
        prev = e.ts
        if e.author_id is not None and e.author_id not in people:
            people.append(e.author_id)
        if e.superseded_by is not None:
            continue
        if e.kind == "part_used":
            parts.append(dict(e.data, event_id=str(e.id)))
        if e.result in tries:
            tries[e.result] += 1
        if e.kind == "handover":
            handover = e
    return TimelineFacts(downtime_seconds=max(0, int((end - incident.started_at).total_seconds())), gaps=gaps,
                         people=people, parts=parts, tries=tries, handover=handover)


# ---- status --------------------------------------------------------------------------------

def _refresh_search(s: TenantSession, incident_id: UUID) -> None:
    i = get(s, incident_id)
    texts = [i.title, i.fault_code or "", i.fix_text or "", i.summary or "", i.machine_model or ""]
    for e in list_events(s, incident_id):
        if e.kind != "status_change" and e.superseded_by is None and e.text:
            texts.append(e.text)
        if e.kind == "part_used":
            texts.append(str(e.data.get("catalog", "")))
    blob = "\n".join(t for t in texts if t)[:MAX_SEARCH_TEXT]
    execute(s, "update incident set search_text = :b where id = :id", b=blob, id=incident_id)


def set_status(s: TenantSession, incident_id: UUID, to_status: str, *, note: Optional[str] = None,
               fix_text: Optional[str] = None, defer: Optional[Mapping[UUID, str]] = None) -> Incident:
    """open <-> monitoring -> resolved (needs what fixed it) -> closed (containment done, cancelled or deferred).
    A resolved incident can be reopened. Every change is a status_change event."""
    if to_status not in STATUSES:
        raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
    cur = get(s, incident_id)
    if to_status not in TRANSITIONS[cur.status]:
        raise StoreInvalidTransition(f"cannot move a {cur.status} incident to {to_status}",
                                     details={"from": cur.status, "to": to_status,
                                              "allowed": sorted(TRANSITIONS[cur.status])})
    note_ = _text(note, "note", MAX_TEXT)
    data: dict[str, Any] = {"from": cur.status, "to": to_status}
    sets = ["status = :to", "updated_at = now()"]
    params: dict[str, Any] = {"to": to_status, "id": incident_id, "f": cur.status}
    if to_status == "resolved":
        fix = _text(fix_text, "fix_text", MAX_FIX)
        if not fix:
            raise _bad("fix_text", "say briefly what fixed it before resolving")
        sets += ["resolved_at = now()", "fix_text = :fix"]
        params["fix"] = fix
        data["fix"] = fix
    elif to_status == "open":
        sets.append("resolved_at = null")
    elif to_status == "closed":
        reasons = {UUID(str(k)): _text(v, "defer", MAX_REASON) for k, v in (defer or {}).items()}
        if any(v is None for v in reasons.values()):
            raise _bad("defer", "say why each deferred containment item is deferred")
        open_c = rows(s, "select id from incident_action where incident_id = :i and kind = 'containment' "
                         "and status = 'open' and deferred_reason is null", i=incident_id)
        left = [r.id for r in open_c if r.id not in reasons]
        if left:
            raise StoreInvalidTransition(
                "every containment item must be done or explicitly deferred before closing",
                details={"open_containment": [str(x) for x in left]})
        for aid, why in reasons.items():
            n = execute(s, "update incident_action set deferred_reason = :r where id = :a and incident_id = :i "
                           "and kind = 'containment' and status = 'open'", r=why, a=aid, i=incident_id)
            if n == 1:
                data.setdefault("deferred", []).append({"action_id": str(aid), "reason": why})
        sets.append("closed_at = now()")
    n = execute(s, f"update incident set {', '.join(sets)} where id = :id and status = :f", **params)
    if n != 1:     # changed by someone else between the read and the write
        raise StoreInvalidTransition("the incident changed meanwhile; reload it", details={"from": cur.status})
    label = {"open": "Reopened", "monitoring": "Monitoring", "resolved": "Resolved", "closed": "Closed"}[to_status]
    body = data.get("fix") if to_status == "resolved" else note_
    _insert_event(s, incident_id, "status_change", f"{label}: {body}" if body else label, data=data)
    if to_status in KNOWLEDGE_STATUSES:
        _refresh_search(s, incident_id)
    return get(s, incident_id)


# ---- summary -------------------------------------------------------------------------------

def _map_summary(r: Any) -> Summary:
    return Summary(id=r.id, incident_id=r.incident_id, origin=r.origin, text=r.text, body=_json(r.body, {}),
                   model=r.model, created_by=r.created_by, created_at=r.created_at)


def save_summary(s: TenantSession, incident_id: UUID, *, text: str, body: Mapping[str, Any], origin: str,
                 model: Optional[str] = None) -> Summary:
    """Keep a new summary version (AI or a person's edit) and make it the incident's current summary."""
    if origin not in SUMMARY_ORIGINS:
        raise _bad("origin", "origin must be ai or person", allowed=list(SUMMARY_ORIGINS))
    t = _text(text, "summary", MAX_SUMMARY, required=True)
    if not isinstance(body, Mapping):
        raise _bad("body", "body must be an object")
    get(s, incident_id)
    r = one_or_none(
        s, "insert into incident_summary (id, tenant_id, incident_id, origin, text, body, model, created_by) values "
           "(:id, :t, :i, :o, :x, cast(:b as jsonb), :m, :u) returning id, incident_id, origin, text, body, model, "
           "created_by, created_at",
        id=uuid7(), t=s.tenant_id, i=incident_id, o=origin, x=t, b=json.dumps(dict(body)),
        m=(model or None) and model[:200], u=s.user_id)
    execute(s, "update incident set summary = :x, updated_at = now() where id = :id", x=t, id=incident_id)
    if get(s, incident_id).status in KNOWLEDGE_STATUSES:
        _refresh_search(s, incident_id)
    return _map_summary(r)


def list_summaries(s: TenantSession, incident_id: UUID) -> list[Summary]:
    get(s, incident_id)
    got = rows(s, "select id, incident_id, origin, text, body, model, created_by, created_at from incident_summary "
                  "where incident_id = :i order by id limit :n", i=incident_id, n=MAX_SUMMARIES)
    return [_map_summary(r) for r in got]


# ---- actions -------------------------------------------------------------------------------

def _action(s: TenantSession, action_id: UUID) -> Action:
    r = one_or_none(s, f"select {_A_COLS} {_A_FROM} where a.id = :id", id=action_id)
    if r is None:
        raise StoreNotFound(f"incident_action {action_id} not found",
                            details={"table": "incident_action", "id": str(action_id)})
    return _map_action(r)


def get_action(s: TenantSession, action_id: UUID) -> Action:
    return _action(s, action_id)


def add_action(s: TenantSession, incident_id: UUID, a: ActionIn) -> Action:
    """A containment, corrective or preventive item, optionally from an event (a person confirms each)."""
    if a.kind not in ACTION_KINDS:
        raise _bad("kind", f"kind must be one of {list(ACTION_KINDS)}", allowed=list(ACTION_KINDS))
    title = _text(a.title, "title", 300, required=True)
    cur = _writable(s, incident_id)
    if a.source_event_id is not None:
        r = one_or_none(s, "select incident_id from incident_event where id = :id", id=a.source_event_id)
        if r is None or r.incident_id != cur.id:
            raise _bad("source_event_id", "the source event must belong to this incident")
    aid = uuid7()
    execute(s, "insert into incident_action (id, tenant_id, incident_id, kind, title, owner_id, due_on, "
               "source_event_id, created_by) values (:id, :t, :i, :k, :title, :o, :d, :e, :u)",
            id=aid, t=s.tenant_id, i=cur.id, k=a.kind, title=title, o=a.owner_id, d=a.due_on, e=a.source_event_id,
            u=s.user_id)
    _touch(s, cur.id)
    return _action(s, aid)


def get_action(s: TenantSession, action_id: UUID) -> Action:
    return _action(s, action_id)


def update_action(s: TenantSession, action_id: UUID, *, status: Any = UNSET, owner_id: Any = UNSET,
                  due_on: Any = UNSET, title: Any = UNSET) -> Action:
    cur = _action(s, action_id)
    sets, params = [], {"id": action_id}
    if status is not UNSET:
        if status not in ACTION_STATUSES:
            raise _bad("status", f"status must be one of {list(ACTION_STATUSES)}", allowed=list(ACTION_STATUSES))
        sets.append("status = :st")
        sets.append("done_at = now()" if status == "done" else "done_at = null")
        params["st"] = status
    if owner_id is not UNSET:
        sets.append("owner_id = :o")
        params["o"] = owner_id
    if due_on is not UNSET:
        sets.append("due_on = :d")
        params["d"] = due_on
    if title is not UNSET:
        sets.append("title = :title")
        params["title"] = _text(title, "title", 300, required=True)
    if sets:
        execute(s, f"update incident_action set {', '.join(sets)} where id = :id", **params)
        _touch(s, cur.incident_id)
    return _action(s, action_id)


def list_actions(s: TenantSession, incident_id: UUID) -> list[Action]:
    get(s, incident_id)
    got = rows(s, f"select {_A_COLS} {_A_FROM} where a.incident_id = :i order by a.id limit :n", i=incident_id,
               n=MAX_ACTIONS)
    return [_map_action(r) for r in got]


def open_actions(s: TenantSession, *, machine_id: Optional[UUID] = None, limit: int = 50) -> list[Action]:
    """Open items (not deferred) for the dashboard or one machine page, soonest due first."""
    where, params = ["a.status = 'open'", "a.deferred_reason is null"], {"n": max(1, min(limit, 200))}
    if machine_id is not None:
        where.append("i.machine_id = :m")
        params["m"] = machine_id
    got = rows(s, f"select {_A_COLS} {_A_FROM} where {' and '.join(where)} "
                  "order by a.due_on nulls last, a.id limit :n", **params)
    return [_map_action(r) for r in got]


def action_work_order(s: TenantSession, action_id: UUID) -> Action:
    """Open a work order in this app for an action item (once; a second call returns the same one)."""
    cur = _action(s, action_id)
    if cur.work_order_id is not None:
        return cur
    if cur.status != "open":
        raise StoreInvalidTransition("only an open action item can become a work order",
                                     details={"status": cur.status, "allowed": ["open"]})
    now = _now()
    ext = f"INC-{action_id.hex[-10:].upper()}"
    desc = f"{cur.title} ({cur.kind} action from incident: {cur.incident_title})"[:2000]
    wo_type = "preventive" if cur.kind == "preventive" else "corrective"
    r = one_or_none(
        s, "insert into work_order (tenant_id, machine_id, opened_on, description, source_format, external_id, "
           "opened_at, wo_type, match_status, match_method, match_reason) values (:t, :m, :on, :d, :fmt, :ext, :at, "
           ":typ, :ms, 'incident', :why) on conflict (tenant_id, source_format, external_id) do update set "
           "description = excluded.description returning id",
        t=s.tenant_id, m=cur.machine_id, on=now.date(), d=desc, fmt=WORK_ORDER_FORMAT, ext=ext, at=now, typ=wo_type,
        ms="manual" if cur.machine_id else "unmatched", why=f"created from incident action {action_id}")
    execute(s, "update incident_action set work_order_id = :w where id = :id", w=r.id, id=action_id)
    return _action(s, action_id)


# ---- knowledge: "Seen before" -----------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9]+")


def _word_query(text_: Optional[str], joiner: str = " | ") -> Optional[str]:
    """Words of free text as a tsquery string, OR (similarity) or AND (search); letters and digits only, so
    it is always valid."""
    words: list[str] = []
    for w in _WORD.findall((text_ or "").lower()):
        if len(w) >= 3 and w not in words:
            words.append(w)
    return joiner.join(words[:MAX_QUERY_WORDS]) or None


def _similar(s: TenantSession, *, machine_id: Optional[UUID], fault_code: Optional[str], text_: Optional[str],
             limit: int, exclude_id: Optional[UUID], require_text: bool) -> list[Similar]:
    n = max(1, min(int(limit), MAX_SIMILAR))
    oem = model = None
    if machine_id is not None:
        r = one_or_none(s, "select oem, model from machine where id = :id", id=machine_id)
        if r is not None:
            oem, model = r.oem, r.model
    q = _word_query(text_, " & " if require_text else " | ")
    key = _code_key(normalize_fault_code(fault_code)) if fault_code and fault_code.strip() else None
    if require_text and q is None:
        return []
    sql = f"""
    with q as (select case when cast(:q as text) is null then null
                           else to_tsquery('english', cast(:q as text)) end as tq),
    scored as (
      select {_I_COLS},
        coalesce(i.machine_id = cast(:m as uuid), false) as same_machine,
        coalesce(cast(:model as text) is not null and lower(m.model) = lower(cast(:model as text))
           and coalesce(lower(m.oem), '') = coalesce(lower(cast(:oem as text)), '')
           and i.machine_id is distinct from cast(:m as uuid), false) as same_model,
        coalesce(cast(:key as text) is not null
           and regexp_replace(upper(coalesce(i.fault_code, '')), '[^A-Z0-9]', '', 'g') = cast(:key as text), false) as same_code,
        coalesce(ts_rank(i.search_tsv, q.tq), 0) as rank,
        coalesce(i.search_tsv @@ q.tq, false) as text_hit
      {_I_FROM} cross join q
      where i.status in ('resolved', 'closed') and i.id is distinct from cast(:ex as uuid)
    )
    select * from scored
    where {"text_hit" if require_text else "(same_machine or same_model or same_code or text_hit)"}
    order by (case when same_machine then 3 else 0 end + case when same_model then 2 else 0 end
              + case when same_code then 3 else 0 end + rank * 4) desc, resolved_at desc nulls last, id desc
    limit :n
    """
    got = rows(s, sql, q=q, m=machine_id, model=model, oem=oem, key=key, ex=exclude_id, n=n)
    out: list[Similar] = []
    for r in got:
        reasons = []
        if r.same_machine:
            reasons.append("Same machine")
        if r.same_model:
            reasons.append(f"Same model ({' '.join(x for x in (r.machine_oem, r.machine_model) if x)})")
        if r.same_code:
            reasons.append(f"Same fault code {r.fault_code}")
        if r.text_hit:
            reasons.append("Similar words in the record")
        score = 3 * r.same_machine + 2 * r.same_model + 3 * r.same_code + 4 * float(r.rank)
        out.append(Similar(incident=_map(r), score=round(score, 3), reasons=reasons))
    return out


def list_similar(s: TenantSession, machine_id: Optional[UUID], fault_code: Optional[str], text: Optional[str],
                 limit: int = 5, *, exclude_id: Optional[UUID] = None) -> list[Similar]:
    """Resolved or closed incidents like this one: same machine, same model (OEM + model), same fault code
    (punctuation ignored) or similar words (Postgres full-text), best first, each with why it matched."""
    return _similar(s, machine_id=machine_id, fault_code=fault_code, text_=text, limit=limit, exclude_id=exclude_id,
                    require_text=False)


def search_resolved(s: TenantSession, query: str, limit: int = 10) -> list[Similar]:
    """Full-text search over resolved and closed incidents (title, fault code, fix, summary, events)."""
    return _similar(s, machine_id=None, fault_code=None, text_=query, limit=limit, exclude_id=None,
                    require_text=True)


# ---- parts used: lifecycle and spares ------------------------------------------------------------

def part_status(s: TenantSession, catalogs: Sequence[str]) -> dict[str, PartStatus]:
    """Latest catalog lifecycle status (with its source) and storeroom quantity per base catalog number."""
    wanted = sorted({c for c in catalogs if c})[:50]
    if not wanted:
        return {}
    life = {r.catalog_number: r for r in rows(
        s, "select distinct on (p.catalog_number) p.catalog_number, l.status, l.source_url from catalog_part p "
           "join lifecycle_record l on l.catalog_part_id = p.id where p.catalog_number = any(:c) "
           "order by p.catalog_number, l.checked_on desc, l.id", c=wanted)}
    shelf = {r.catalog: int(r.qty or 0) for r in rows(
        s, "select coalesce(p.catalog_number, upper(trim(si.raw_part_number))) as catalog, sum(si.quantity) as qty "
           "from storeroom_item si left join catalog_part p on p.id = si.catalog_part_id "
           "where p.catalog_number = any(:c) or upper(trim(si.raw_part_number)) = any(:c) "
           "group by 1", c=wanted)}
    return {c: PartStatus(catalog=c, lifecycle_status=life[c].status if c in life else None,
                          lifecycle_source=life[c].source_url if c in life else None, on_shelf=shelf.get(c, 0))
            for c in wanted}


__all__ = [
    "ACTION_KINDS", "ACTION_STATUSES", "EVENT_KINDS", "KNOWLEDGE_STATUSES", "OPEN_STATUSES", "RESULTS", "SEVERITIES",
    "SEVERITY_LABELS", "STATUSES", "SUMMARY_ORIGINS", "TRANSITIONS", "USER_KINDS", "WORK_ORDER_FORMAT", "Action",
    "ActionIn", "DowntimeRef", "Event", "EventIn", "Incident", "IncidentIn", "PartStatus", "Similar", "Summary",
    "TimelineFacts", "UNSET", "action_work_order", "add_action", "add_event", "create", "downtime_event", "get",
    "get_action", "get_event", "list_actions", "list_events", "list_incidents", "list_similar", "list_summaries",
    "normalize_fault_code", "open_actions", "part_status", "save_summary", "search_resolved", "set_status",
    "timeline_facts", "update_action",
]
