"""Alerts people trust, live (brief 290): rule hits from live data, routed to the right person on shift, kept quiet.

GET  /lines/{line_id}/live-alerts           my alerts for the line now: why, who else got it, and my choices
POST /lines/{line_id}/live-alerts/act       acknowledge, snooze (hours) or mark 'not useful' one alert (mine only)
GET  /me/live-alerts/weekly                 my week in one line: alerts I handled: acted on, snoozed, not useful

What fires is ``rules.live_alerts`` (fixed rules, each threshold cited: a stop longer than the p90 of the last 4 weeks,
OEE under target for 30 min, the same fault 3 times in a shift, a tag gone quiet). Routing is by department and shift from
the people tree and never reaches someone off shift. One alert per cause per hour, with a count. A person's choices
(acknowledged, snoozed, not useful) live in ``store.inbox_state`` under their own user id, so they follow them to the
phone and feed the alert-quality numbers (brief 240). Delivery (push, email digest) is brief 204's: this route only
decides what is worth a look. Read-only toward PLCs, MES and CMMS: nothing here writes to any of them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional, Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from rules import live_alerts as la

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["live-alerts"])

HISTORY_DAYS = 28
DOWN_STATES = frozenset({"stopped", "faulted"})
DEFAULT_SHIFT_HOURS = 8
ITEM_PREFIX = "livealert:"


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


# ---- shapes ---------------------------------------------------------------------------------

class LiveAlertOut(BaseModel):
    id: str = Field(description="Stable id of the cause on this line; send it back to act on the alert")
    kind: str
    label: str
    title: str
    state: Literal["open", "acknowledged", "resolved"]
    count: int = Field(description="Times the cause fired inside the hour: one alert, not one per hit")
    first_at: datetime
    last_at: datetime
    value: float
    threshold: float
    unit: str
    why: str
    source_id: str
    source: str = Field(description="Where the threshold comes from")
    link: str
    department: str
    sent_to: list[str] = Field(description="Who on shift in that department got it")
    snoozed_until: Optional[datetime] = None


class LiveAlertsOut(BaseModel):
    line_id: UUID
    as_of: datetime
    shift: Optional[str]
    alerts: list[LiveAlertOut]
    quiet_note: str
    nobody_on_shift: list[str] = Field(description="Departments with an alert but nobody on shift to get it")
    sample: bool = False


class ActIn(BaseModel):
    alert_id: str = Field(min_length=1, max_length=180)
    action: Literal["acknowledge", "snooze", "not_useful"]
    snooze_hours: Optional[float] = Field(default=None, gt=0, le=la.MAX_SNOOZE_HOURS)


class ActOut(BaseModel):
    alert_id: str
    action: str
    snoozed_until: Optional[datetime] = None


class WeeklyOut(BaseModel):
    handled: int
    acknowledged: int
    snoozed: int
    not_useful: int
    line: str
    useful_pct: float


# ---- gathering (the only place that touches the store) ----------------------------------------------

@dataclass
class Facts:
    machine_names: dict[str, str] = field(default_factory=dict)
    stops: list[la.StopFact] = field(default_factory=list)
    history: dict[str, list[float]] = field(default_factory=dict)
    faults: list[la.FaultFact] = field(default_factory=list)
    tags: list[la.TagFact] = field(default_factory=list)
    oee: list[la.OeeSample] = field(default_factory=list)
    oee_target: Optional[float] = None
    shift: Optional[str] = None
    shift_start: datetime = field(default_factory=_now)
    people: list[la.Person] = field(default_factory=list)


def _reason(d: Any) -> str:
    return (getattr(d, "reason_text", None) or getattr(d, "reason_code", None) or "unplanned stop").strip()


def gather(s: Any, line_id: UUID, now: datetime) -> Facts:
    """Read-only reads: live machine states and downtime, process tags, the shift calendar and the people tree."""
    import store
    from store import line_members, live, org, process_params, shifts

    f = Facts(shift_start=now - timedelta(hours=DEFAULT_SHIFT_HOURS))
    machines = list(store.machines.list(s, line_id=line_id, limit=100).items)
    ids = [m.id for m in machines]
    f.machine_names = {str(m.id): m.name for m in machines}
    downs = live.downtime_between(s, ids, now - timedelta(days=HISTORY_DAYS), now) if ids else []
    for d in downs:
        if d.state not in DOWN_STATES:
            continue
        mid, why = str(d.machine_id), _reason(d)
        name = f.machine_names.get(mid, "Machine")
        if d.ended_at is None:
            f.stops.append(la.StopFact(mid, name, why, d.started_at))
        else:
            f.history.setdefault(f"{mid}|{why}", []).append((d.ended_at - d.started_at).total_seconds() / 60)
        if d.state == "faulted" and d.reason_code:
            f.faults.append(la.FaultFact(mid, name, d.reason_code, d.started_at))
    states = live.machine_states(s, ids) if ids else {}
    for m in machines:
        running = getattr(states.get(m.id), "state", None) == "running"
        for p in process_params.list_parameters(s, m.id, limit=50).items:
            f.tags.append(la.TagFact(str(p.id), p.name, str(m.id), p.last_ts, running))
    cal = shifts.get_calendar(s, line_id)
    if cal is not None:
        from rules import shift as shift_rules
        c = shift_rules.Calendar(cal.tz, tuple(shift_rules.ShiftDef(x["name"], _t(x["start"]), _t(x["end"]))
                                               for x in cal.shifts))
        w = shift_rules.shift_at(c, now)
        f.shift, f.shift_start = (w.name, w.start) if w else (None, f.shift_start)
    snapshot = org.load(s)
    members = {str(m.user_id) for m in line_members.list_for_line(s, line_id) if m.active}
    for uid in sorted(members):
        dept = snapshot.department_of(uid)
        person = snapshot.people.get(uid)
        f.people.append(la.Person(uid, (person.name if person and person.name else uid), dept.key if dept else None))
    return f


def _t(v: Any):
    from datetime import time
    if isinstance(v, time):
        return v
    h, m = str(v).split(":")[:2]
    return time(int(h), int(m))


# ---- assembling (pure) -------------------------------------------------------------------------------

def candidates(f: Facts, line_id: str, now: datetime) -> list[la.Candidate]:
    hits = la.long_stops(line_id, f.stops, f.history, now)
    hits += la.repeat_faults(line_id, f.faults, f.shift_start, now)
    hits += la.quiet_tags(line_id, f.tags, now)
    if f.oee_target is not None:
        hits += la.oee_below_target(line_id, f.oee, f.oee_target, now)
    return hits


def item_id(group_key: str) -> str:
    return f"{ITEM_PREFIX}{group_key}"[:200]


def choices_from(entries: Sequence[Any]) -> dict[str, la.Choice]:
    """Rebuild a person's choices from their inbox_state rows (own rows only)."""
    out: dict[str, la.Choice] = {}
    for e in entries:
        if not e.item_id.startswith(ITEM_PREFIX):
            continue
        snap = e.snapshot or {}
        key = e.item_id[len(ITEM_PREFIX):]
        act = snap.get("action")
        out[key] = la.Choice(snoozed_until=e.until if e.state == "snoozed" else None,
                             not_useful_at=e.at if act == "not_useful" else None,
                             acknowledged_at=e.at if act == "acknowledge" else None)
    return out


def build(f: Facts, line_id: UUID, me: str, choices: dict[str, la.Choice], now: datetime) -> LiveAlertsOut:
    lid = str(line_id)
    hits = candidates(f, lid, now)
    live_keys = {h.group_key for h in hits}
    raised = la.one_per_hour(hits)
    mine: list[LiveAlertOut] = []
    empty: set[str] = set()
    for a in la.visible(raised, choices, now):
        got = la.recipients(a.last, f.people, f.shift)
        if not got:
            empty.add(a.last.department)
        if me not in {p.user_id for p in got}:
            continue                                             # not routed to me: never shown, never pushed
        ch = choices.get(a.group_key)
        c = a.last
        mine.append(LiveAlertOut(
            id=a.group_key, kind=c.kind, label=la.LABELS[c.kind], title=c.title,
            state=la.state_of(a, ch, a.group_key in live_keys), count=a.count, first_at=a.first_at, last_at=a.last_at,
            value=c.value, threshold=c.threshold, unit=c.unit, why=c.why, source_id=c.source.id, source=c.source.text,
            link=c.link, department=c.department, sent_to=[p.name for p in got],
            snoozed_until=ch.snoozed_until if ch else None))
    note = ("One alert per cause per hour. Snooze or mark not useful and it stays quiet for you."
            if mine else "Nothing needs a look right now.")
    return LiveAlertsOut(line_id=line_id, as_of=now, shift=f.shift, alerts=mine, quiet_note=note,
                         nobody_on_shift=sorted(empty))


# ---- routes -----------------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/live-alerts", response_model=LiveAlertsOut)
def my_live_alerts(line_id: UUID, principal=Depends(require("plant:read"))) -> LiveAlertsOut:
    import store
    from store import inbox_state

    now = _now()
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        f = gather(s, line_id, now)
        choices = choices_from(inbox_state.list_state(s, now))
    return build(f, line_id, str(principal.user_id), choices, now)


@router.post("/lines/{line_id}/live-alerts/act", response_model=ActOut)
def act(line_id: UUID, body: ActIn, principal=Depends(require("plant:read"))) -> ActOut:
    import store
    from store import inbox_state

    if not body.alert_id.split(":", 2)[1:2] or body.alert_id.split(":")[1] != str(line_id):
        raise HTTPException(422, "That alert is not on this line")
    if body.action == "snooze" and body.snooze_hours is None:
        raise HTTPException(422, "Say how many hours to snooze")
    now = _now()
    until = now + timedelta(hours=body.snooze_hours) if body.action == "snooze" and body.snooze_hours else None
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        inbox_state.put_state(s, [inbox_state.EntryIn(
            item_id=item_id(body.alert_id), state="snoozed" if until else "done", until=until,
            snapshot={"action": body.action, "line_id": str(line_id)})], now)
    return ActOut(alert_id=body.alert_id, action=body.action, snoozed_until=until)


@router.get("/me/live-alerts/weekly", response_model=WeeklyOut)
def weekly(principal=Depends(require("plant:read"))) -> WeeklyOut:
    from store import inbox_state

    now = _now()
    with tenant_db(principal) as s:
        entries = [e for e in inbox_state.list_state(s, now) if e.item_id.startswith(ITEM_PREFIX)
                   and now - e.at < timedelta(days=7)]
    ack = sum(1 for e in entries if (e.snapshot or {}).get("action") == "acknowledge")
    nu = sum(1 for e in entries if (e.snapshot or {}).get("action") == "not_useful")
    sn = sum(1 for e in entries if (e.snapshot or {}).get("action") == "snooze")
    h = la.Handled(acknowledged=ack, snoozed=sn, not_useful=nu)
    return WeeklyOut(handled=h.total, acknowledged=ack, snoozed=sn, not_useful=nu, line=la.weekly_line(h),
                     useful_pct=la.usefulness_pct(nu, h.total))


__all__ = ["build", "choices_from", "gather", "router"]
