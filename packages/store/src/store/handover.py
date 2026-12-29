"""Shift handover that writes itself (brief 289), per line.

* ``select_items`` (pure, fixed rules): which of a shift's records go into the handover. Order and caps:
  1. anything still down (open stops), 2. safety-tagged HMI alarms, 3. the top 3 losses by minutes,
  4. open work orders, 5. fixes captured in the shift. Every item keeps the id and in-app link of its source.
* ``collect``: reads the shift's records for one line (stops, HMI alarms, open work orders, incident fixes).
* ``build_draft``: collect -> select -> store. A rebuild of a draft keeps the lead's note and voice note.
* ``update_notes``, ``sign`` (outgoing lead, freezes the content), ``acknowledge`` (a different person).
* ``waiting``: signed and not acknowledged, with how long; ``overdue`` after ``ACK_DEADLINE`` (30 min).
* ``search``: the line's handovers, newest first, text-searchable, cursor paged.

No model writes anything stored here: the summary is a fixed template over the items. Read-only toward plant systems.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .not_read import NotRead, line_not_read, merge_not_read, not_read_sentence
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

STATUSES = ("draft", "signed", "acknowledged")
KINDS = ("down", "safety", "loss", "work_order", "fix")
ACK_DEADLINE = timedelta(minutes=30)
MAX_WINDOW = timedelta(hours=24)
TOP_LOSSES = 3
CAPS = {"down": 5, "safety": 5, "loss": TOP_LOSSES, "work_order": 3, "fix": 3}
MAX_ALARM_ROWS = 2_000

# Safety tag for an HMI alarm: its own text or area names a safety function. Fixed words, no model.
_SAFETY = re.compile(r"\b(e-?stop|emergency[ -]stop|safety|guard|light[ -]curtain|interlock|safe torque|sto|lock-?out)\b",
                     re.IGNORECASE)


def is_safety_alarm(text: str, area: str = "") -> bool:
    return bool(_SAFETY.search(f"{text} {area}"))


@dataclass(frozen=True)
class Candidate:
    kind: str                       # one of KINDS
    text: str
    source_kind: str                # stop | incident | alarm | work_order
    source_id: str
    href: str
    minutes: Optional[float] = None
    at: Optional[datetime] = None   # when it happened (tie-break and display)


@dataclass(frozen=True)
class Item:
    kind: str
    rank: int
    text: str
    minutes: Optional[float]
    safety: bool
    source_kind: str
    source_id: str
    href: str


@dataclass(frozen=True)
class Handover:
    id: UUID
    line_id: UUID
    shift_name: str
    start_at: datetime
    end_at: datetime
    status: str
    items: list[Item]
    numbers: dict[str, Any]
    summary: str
    lead_note: Optional[str]
    voice_note: Optional[str]
    signed_by: Optional[UUID]
    signed_name: Optional[str]
    signed_at: Optional[datetime]
    acknowledged_name: Optional[str]
    acknowledged_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    not_read: NotRead = None          # what of the shift was not read: when it was built or signed, and known since


@dataclass(frozen=True)
class Waiting:
    id: UUID
    line_id: UUID
    shift_name: str
    signed_name: Optional[str]
    signed_at: datetime
    minutes_waiting: int
    overdue: bool


@dataclass
class Facts:
    """What `collect` read for one shift; `select_items` and the template work from this alone."""
    stops: list[Candidate] = field(default_factory=list)          # closed unplanned stops, one per stop
    still_down: list[Candidate] = field(default_factory=list)
    alarms: list[Candidate] = field(default_factory=list)         # raised alarms (safety flag decided at collect)
    work_orders: list[Candidate] = field(default_factory=list)
    fixes: list[Candidate] = field(default_factory=list)
    safety_alarms: list[Candidate] = field(default_factory=list)


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def _text(v: Optional[str], name: str, limit: int, *, required: bool = False) -> Optional[str]:
    t = (v or "").strip()
    if not t:
        if required:
            raise _bad(name, f"{name} is required")
        return None
    if len(t) > limit:
        raise _bad(name, f"{name} is at most {limit} characters")
    return t


def _aware(ts: datetime, name: str) -> datetime:
    if ts.tzinfo is None:
        raise _bad(name, f"{name} must carry a time zone")
    return ts.astimezone(timezone.utc)


# ---- the selection rules (pure) -----------------------------------------------------------------------

def group_losses(stops: Sequence[Candidate]) -> list[Candidate]:
    """Stops grouped by their text (the stop reason); minutes summed. Biggest first, then name, so ties are stable."""
    mins: dict[str, float] = defaultdict(float)
    count: dict[str, int] = defaultdict(int)
    first: dict[str, Candidate] = {}
    for c in stops:
        mins[c.text] += c.minutes or 0.0
        count[c.text] += 1
        first.setdefault(c.text, c)
    out = []
    for name, m in mins.items():
        c = first[name]
        n = count[name]
        label = f"{name}: {round(m)} min in {n} stop{'s' if n != 1 else ''}"
        out.append(Candidate("loss", label, c.source_kind, c.source_id, c.href, round(m, 1), c.at))
    return sorted(out, key=lambda c: (-(c.minutes or 0), c.text))


def select_items(f: Facts) -> list[Item]:
    """The rules that pick what goes in, in the order it is read: still down, safety alarms, top losses,
    open work orders, fixes. Each group is capped (``CAPS``); nothing is invented, every item has a source."""
    newest = lambda c: -(c.at.timestamp() if c.at else 0)  # noqa: E731
    groups: list[tuple[str, list[Candidate]]] = [
        ("down", sorted(f.still_down, key=newest)),
        ("safety", sorted(f.safety_alarms, key=newest)),
        ("loss", group_losses(f.stops)),
        ("work_order", sorted(f.work_orders, key=lambda c: (c.at is None, c.at.timestamp() if c.at else 0, c.source_id))),
        ("fix", sorted(f.fixes, key=newest)),
    ]
    items: list[Item] = []
    seen: set[tuple[str, str]] = set()
    for kind, cands in groups:
        taken = 0
        for c in cands:
            key = (c.source_kind, c.source_id)
            if taken >= CAPS[kind] or (key in seen and kind != "loss"):
                continue
            seen.add(key)
            taken += 1
            items.append(Item(kind=kind, rank=len(items) + 1, text=c.text[:300], minutes=c.minutes,
                              safety=kind == "safety", source_kind=c.source_kind, source_id=c.source_id, href=c.href))
    return items


def numbers_of(f: Facts) -> dict[str, Any]:
    return {"stop_count": len(f.stops), "stop_minutes": round(sum(c.minutes or 0 for c in f.stops), 1),
            "still_down": len(f.still_down), "safety_alarms": len(f.safety_alarms), "alarms_raised": len(f.alarms),
            "open_work_orders": len(f.work_orders), "fixes": len(f.fixes)}


def _downtime_kept(d: Any) -> dict[str, Any]:
    """What the handover is signed with: the number's source and the other source's total at the time."""
    other = d.other
    return {"source": d.source, "minutes": d.minutes, "stops": d.stops, "stopped_minutes": d.stopped_minutes,
            "start": d.start.isoformat(), "end": d.end.isoformat(),
            "other": None if other is None else
            {"source": other.source, "minutes": other.minutes, "stops": other.stops},
            "difference_minutes": d.difference_minutes, "log_from": d.log_from.isoformat() if d.log_from else None}


def summary_of(shift_name: str, n: dict[str, Any], items: Sequence[Item]) -> str:
    """One fixed sentence set from the numbers: what a person reads first. Not model-written."""
    parts = [f"Shift {shift_name}: {n['stop_count']} unplanned stop{'s' if n['stop_count'] != 1 else ''}, "
             f"{round(n['stop_minutes'])} min of downtime."]
    if (n.get("downtime") or {}).get("source") == "work_orders":
        parts.append("Counted from work orders: there is no stop log for this shift.")
    if n["still_down"]:
        parts.append(f"{n['still_down']} still down.")
    if n["safety_alarms"]:
        parts.append(f"{n['safety_alarms']} safety alarm{'s' if n['safety_alarms'] != 1 else ''} raised.")
    top = next((i for i in items if i.kind == "loss"), None)
    if top:
        parts.append(f"Biggest loss: {top.text}.")
    if n["open_work_orders"]:
        parts.append(f"{n['open_work_orders']} work order{'s' if n['open_work_orders'] != 1 else ''} open.")
    return " ".join(parts)


# ---- reading the shift's records ----------------------------------------------------------------------

def collect(s: TenantSession, line_id: UUID, start_at: datetime, end_at: datetime, *,
            downtime: Any = None) -> Facts:
    """The shift's own records for one line. Bounded; every candidate carries its source id and app link.
    ``downtime`` is the shift's ``rules.downtime`` choice (the services pass it: this package cannot import rules);
    without it the stops are the stop log's."""
    require_visible(s, "line", line_id)
    lid = str(line_id)
    f = Facts()
    if downtime is not None:
        for x in downtime.records:
            wo = x.source == "work_orders"
            f.stops.append(Candidate(
                "loss", str(x.reason_text or x.reason_code or "Unreasoned stop"), "work_order" if wo else "stop", x.id,
                f"/work-orders?wo={x.id}" if wo else f"/lines/{lid}/live",
                max((min(x.ended_at, end_at) - max(x.started_at, start_at)).total_seconds() / 60.0, 0.0), x.started_at))
    for r in [] if downtime is not None else rows(s, """select d.id, coalesce(nullif(d.reason_text, ''), nullif(d.reason_code, ''), 'Unreasoned stop') as why,
                               extract(epoch from (least(d.ended_at, :b) - greatest(d.started_at, :a))) / 60.0 as mins,
                               d.started_at
                        from downtime_counted d
                        where d.line_id = :l and not d.planned and d.started_at < :b and d.ended_at > :a
                        order by d.started_at limit 2000""", l=line_id, a=start_at, b=end_at):
        f.stops.append(Candidate("loss", str(r.why), "stop", str(r.id), f"/lines/{lid}/live",
                                 max(float(r.mins), 0.0), r.started_at))
    for r in rows(s, """select i.id, i.title, i.started_at, m.name as machine from incident i
                        left join machine m on m.id = i.machine_id
                        where i.line_id = :l and i.status in ('open', 'monitoring') and i.started_at < :b
                        order by i.started_at desc limit 20""", l=line_id, b=end_at):
        who = f"{r.machine}: " if r.machine else ""
        f.still_down.append(Candidate("down", f"Still open: {who}{r.title}", "incident", str(r.id),
                                      f"/incidents/{r.id}", None, r.started_at))
    for r in rows(s, """select e.id, e.alarm_text, e.alarm_key, e.area, e.ts, m.name as machine from alarm_event e
                        join machine m on m.id = e.machine_id
                        where m.line_id = :l and e.kind = 'raised' and e.ts >= :a and e.ts < :b
                        order by e.ts desc limit :n""", l=line_id, a=start_at, b=end_at, n=MAX_ALARM_ROWS):
        label = (r.alarm_text or r.alarm_key).strip()
        c = Candidate("safety" if is_safety_alarm(label, r.area) else "alarm", f"{r.machine}: {label}", "alarm",
                      str(r.id), f"/lines/{lid}/live", None, r.ts)
        f.alarms.append(c)
        if c.kind == "safety":
            f.safety_alarms.append(c)
    for r in rows(s, """select w.id, w.description, w.opened_at, w.opened_on, m.name as machine from work_order w
                        join machine m on m.id = w.machine_id
                        where m.line_id = :l and w.closed_at is null
                        order by coalesce(w.opened_at, w.opened_on::timestamptz) limit 20""", l=line_id):
        when = r.opened_at or (datetime.combine(r.opened_on, datetime.min.time(), tzinfo=timezone.utc)
                               if r.opened_on else None)
        f.work_orders.append(Candidate("work_order", f"Open work order on {r.machine}: {(r.description or 'no description')[:200]}",
                                       "work_order", str(r.id), f"/work-orders?wo={r.id}", None, when))
    for r in rows(s, """select i.id, i.title, i.fix_text, i.resolved_at, m.name as machine from incident i
                        left join machine m on m.id = i.machine_id
                        where i.line_id = :l and i.resolved_at >= :a and i.resolved_at < :b and i.fix_text is not null
                        order by i.resolved_at desc limit 20""", l=line_id, a=start_at, b=end_at):
        who = f"{r.machine}: " if r.machine else ""
        f.fixes.append(Candidate("fix", f"Repair: {who}{r.title}: {r.fix_text[:200]}", "incident", str(r.id),
                                 f"/incidents/{r.id}", None, r.resolved_at))
    return f


# ---- storage ------------------------------------------------------------------------------------------

_COLS = """id, line_id, shift_name, start_at, end_at, status, items, numbers, summary, lead_note, voice_note, signed_by,
           signed_name, signed_at, acknowledged_name, acknowledged_at, created_at, updated_at"""


def _map(r: Any) -> Handover:
    raw = r.items if isinstance(r.items, list) else json.loads(r.items)
    return Handover(
        id=r.id, line_id=r.line_id, shift_name=r.shift_name, start_at=r.start_at, end_at=r.end_at, status=r.status,
        items=[Item(kind=i["kind"], rank=i["rank"], text=i["text"], minutes=i.get("minutes"), safety=bool(i.get("safety")),
                    source_kind=i["source_kind"], source_id=i["source_id"], href=i["href"]) for i in raw],
        numbers=dict(r.numbers), summary=r.summary, lead_note=r.lead_note, voice_note=r.voice_note,
        signed_by=r.signed_by, signed_name=r.signed_name, signed_at=r.signed_at,
        acknowledged_name=r.acknowledged_name, acknowledged_at=r.acknowledged_at, created_at=r.created_at,
        updated_at=r.updated_at)


def _search_text(shift_name: str, summary: str, items: Sequence[Item], lead_note: Optional[str],
                 voice_note: Optional[str]) -> str:
    return " ".join([shift_name, summary, *(i.text for i in items), lead_note or "", voice_note or ""])[:20000]


def _with_not_read(s: TenantSession, h: Handover) -> Handover:
    kept = h.numbers.get("not_read")
    return replace(h, not_read=merge_not_read(kept, line_not_read(s, h.line_id, h.start_at, h.end_at)))


def get(s: TenantSession, handover_id: UUID) -> Handover:
    r = one_or_none(s, f"select {_COLS} from shift_handover where id = :id", id=handover_id)
    if r is None:
        raise StoreNotFound(f"handover {handover_id} not found", details={"table": "shift_handover", "id": str(handover_id)})
    return _with_not_read(s, _map(r))


def find(s: TenantSession, line_id: UUID, start_at: datetime) -> Optional[Handover]:
    r = one_or_none(s, f"select {_COLS} from shift_handover where line_id = :l and start_at = :a", l=line_id, a=start_at)
    return _map(r) if r else None


def build_draft(s: TenantSession, line_id: UUID, *, shift_name: str, start_at: datetime, end_at: datetime,
                downtime: Any = None) -> Handover:
    """Create the draft for this line and shift, or rebuild it from the records as they are now. The lead's note and
    voice note survive a rebuild. A signed handover is never rebuilt."""
    start_at, end_at = _aware(start_at, "start_at"), _aware(end_at, "end_at")
    if end_at <= start_at:
        raise _bad("end_at", "the shift must end after it starts")
    if end_at - start_at > MAX_WINDOW:
        raise _bad("end_at", "a shift is at most 24 hours")
    name = _text(shift_name, "shift_name", 40, required=True)
    cur = find(s, line_id, start_at)
    if cur is not None and cur.status != "draft":
        raise StoreInvalidTransition("this handover is signed: it can no longer be rebuilt",
                                     details={"status": cur.status, "allowed": ["draft"]})
    facts = collect(s, line_id, start_at, end_at, downtime=downtime)
    items = select_items(facts)
    nums = numbers_of(facts)
    if downtime is not None:
        nums["downtime"] = _downtime_kept(downtime)
    unread = line_not_read(s, line_id, start_at, end_at)
    if unread:
        nums["not_read"] = unread
    summary = summary_of(name, nums, items)
    lead, voice = (cur.lead_note, cur.voice_note) if cur else (None, None)
    st = _search_text(name, summary, items, lead, voice)
    payload = json.dumps([i.__dict__ for i in items])
    if cur is None:
        hid = uuid7()
        execute(s, """insert into shift_handover (id, tenant_id, line_id, shift_name, start_at, end_at, items, numbers,
                      summary, built_by, search_text) values (:id, :t, :l, :n, :a, :b, cast(:items as jsonb),
                      cast(:nums as jsonb), :sum, :u, :st)""", id=hid, t=s.tenant_id, l=line_id, n=name, a=start_at,
                b=end_at, items=payload, nums=json.dumps(nums), sum=summary, u=s.user_id, st=st)
    else:
        hid = cur.id
        execute(s, """update shift_handover set shift_name = :n, end_at = :b, items = cast(:items as jsonb),
                      numbers = cast(:nums as jsonb), summary = :sum, search_text = :st, updated_at = now()
                      where id = :id""", id=hid, n=name, b=end_at, items=payload, nums=json.dumps(nums), sum=summary, st=st)
    return get(s, hid)


def update_notes(s: TenantSession, handover_id: UUID, *, lead_note: Optional[str] = None,
                 voice_note: Optional[str] = None) -> Handover:
    """The outgoing lead edits the written note and the transcript of the spoken one (draft only)."""
    cur = get(s, handover_id)
    if cur.status != "draft":
        raise StoreInvalidTransition("a signed handover can no longer be edited",
                                     details={"status": cur.status, "allowed": ["draft"]})
    lead = cur.lead_note if lead_note is None else _text(lead_note, "lead_note", 4000)
    voice = cur.voice_note if voice_note is None else _text(voice_note, "voice_note", 4000)
    st = _search_text(cur.shift_name, cur.summary, cur.items, lead, voice)
    execute(s, "update shift_handover set lead_note = :ln, voice_note = :vn, search_text = :st, updated_at = now() "
               "where id = :id", id=handover_id, ln=lead, vn=voice, st=st)
    return get(s, handover_id)


def sign(s: TenantSession, handover_id: UUID, name: str) -> Handover:
    """The outgoing lead signs: the content is frozen."""
    cur = get(s, handover_id)
    if cur.status != "draft":
        raise StoreInvalidTransition("only a draft can be signed", details={"status": cur.status, "allowed": ["draft"]})
    nums = {**cur.numbers, "not_read": cur.not_read} if cur.not_read else cur.numbers      # the signed one keeps it
    execute(s, """update shift_handover set status = 'signed', signed_by = :u, signed_name = :n, signed_at = now(),
                  numbers = cast(:nums as jsonb), updated_at = now() where id = :id""", id=handover_id, u=s.user_id,
            n=_text(name, "name", 120, required=True), nums=json.dumps(nums))
    return get(s, handover_id)


def acknowledge(s: TenantSession, handover_id: UUID, name: str) -> Handover:
    """The incoming lead acknowledges a signed handover; it must be someone other than the signer."""
    cur = get(s, handover_id)
    if cur.status != "signed":
        raise StoreInvalidTransition("only a signed handover can be acknowledged",
                                     details={"status": cur.status, "allowed": ["signed"]})
    if cur.signed_by is not None and cur.signed_by == s.user_id:
        raise StoreInvalidTransition("the incoming lead acknowledges, not the person who signed",
                                     details={"status": cur.status})
    execute(s, """update shift_handover set status = 'acknowledged', acknowledged_by = :u, acknowledged_name = :n,
                  acknowledged_at = now(), updated_at = now() where id = :id""", id=handover_id, u=s.user_id,
            n=_text(name, "name", 120, required=True))
    return get(s, handover_id)


def waiting_from(items: Sequence[tuple[UUID, UUID, str, Optional[str], datetime]], now: datetime) -> list[Waiting]:
    """Pure: signed-not-acknowledged handovers with minutes waiting; overdue once past ``ACK_DEADLINE``."""
    out = []
    for hid, lid, shift, who, signed_at in items:
        waited = now - signed_at
        out.append(Waiting(hid, lid, shift, who, signed_at, max(int(waited.total_seconds() // 60), 0), waited > ACK_DEADLINE))
    return out


def waiting(s: TenantSession, line_id: UUID, *, now: Optional[datetime] = None) -> list[Waiting]:
    """Signed and not yet acknowledged, oldest first."""
    require_visible(s, "line", line_id)
    got = rows(s, """select id, line_id, shift_name, signed_name, signed_at from shift_handover
                     where line_id = :l and status = 'signed' order by signed_at limit 20""", l=line_id)
    return waiting_from([(r.id, r.line_id, r.shift_name, r.signed_name, r.signed_at) for r in got],
                        now or datetime.now(timezone.utc))


def search(s: TenantSession, line_id: UUID, *, q: Optional[str] = None, status: Optional[str] = None,
           cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Handover]:
    """The line's handovers, newest shift first. `q` matches the summary, items and notes."""
    require_visible(s, "line", line_id)
    if status is not None and status not in STATUSES:
        raise _bad("status", f"status must be one of {STATUSES}")
    n = clamp_limit(limit)
    key = decode_cursor("shift_handover", cursor)
    where, params = ["line_id = :l"], {"l": line_id, "lim": n + 1}
    if status:
        where.append("status = :st")
        params["st"] = status
    if q and q.strip():
        where.append("search_tsv @@ plainto_tsquery('english', :q)")
        params["q"] = q.strip()[:200]
    if key is not None:
        where.append("(start_at, id) < (cast(:at as timestamptz), cast(:aid as uuid))")
        params["at"], params["aid"] = key[0], key[1]
    got = rows(s, f"select {_COLS} from shift_handover where {' and '.join(where)} "
                  "order by start_at desc, id desc limit :lim", **params)
    nxt = encode_cursor("shift_handover", [got[n - 1].start_at.isoformat(), str(got[n - 1].id)]) if len(got) > n else None
    return Page(items=[_with_not_read(s, _map(r)) for r in got[:n]], next_cursor=nxt)


def to_text(h: Handover) -> str:
    """Plain text of a handover for the weekly review and for sharing: summary, then each item with its source link."""
    unread = not_read_sentence(h.not_read, "this shift")
    out = [f"Handover, shift {h.shift_name}", h.summary, *([unread] if unread else []), ""]
    out += [f"- {i.text} ({i.href})" for i in h.items] or ["- Nothing to report"]
    if h.lead_note:
        out += ["", f"Lead's note: {h.lead_note}"]
    if h.voice_note:
        out += ["", f"Spoken note: {h.voice_note}"]
    return "\n".join(out) + "\n"
