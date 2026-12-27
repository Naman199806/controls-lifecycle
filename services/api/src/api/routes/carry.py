"""Nothing forgotten at shift change (brief 359).

GET  /repairs/{source_kind}/{source_id}          lasting, temporary, or nothing said yet
PUT  /repairs/{source_kind}/{source_id}          one tap: lasting or temporary (repeat-safe)
POST /repairs/{repair_id}/close                  a temporary repair: replaced by a lasting fix, or accepted, name and reason
GET  /lines/{line_id}/repairs                    open temporary repairs of the line
GET  /machines/{machine_id}/repairs              open temporary repairs of the machine
GET  /lines/{line_id}/carried-over               weekly review: temporary older than a week, carried over five shifts
GET  /handover-carry/{kind}/{handover_id}        safety, first hour, temporary repairs and open items of one handover
PUT  /handover-carry/{kind}/{handover_id}        the safety answer and the picks (while the handover is a draft)

``kind`` is "report" (the line's Handover tab) or "handover" (the handover from live data). Signing freezes the view
(``on_signed``). Counting and ordering are ``rules.carried``; no model decides anything. Lists are about machines: nobody
is counted or ranked. Read-only toward plant systems.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from rules import carried as rule

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["carry"])

SourceKind = Literal["ticket", "incident"]
Answer = Literal["lasting", "temporary"]
HandoverKind = Literal["report", "handover"]
UTC = timezone.utc
FIXES_AFTER = timedelta(hours=1)        # a repair saved while the shift was being handed over still belongs to it


class CarriedOut(BaseModel):
    count: int
    unit: Literal["shifts", "days"]
    since: date
    since_shift: Optional[str] = None
    text: str


class CarryItemOut(BaseModel):
    ref: str
    kind: Literal["incident", "ticket", "work_order", "action", "repair", "alarm"]
    text: str
    machine_id: Optional[str] = None
    machine_name: Optional[str] = None
    href: str
    safety: bool = False
    stops_line: bool = False
    due_on: Optional[date] = None
    carried: CarriedOut
    repair_id: Optional[UUID] = None


class RepairOut(BaseModel):
    id: UUID
    source_kind: SourceKind
    source_id: UUID
    answer: Answer
    what: str
    machine_id: Optional[UUID] = None
    machine_name: Optional[str] = None
    href: str
    answered_name: str
    answered_at: datetime
    closed_how: Optional[Literal["replaced", "accepted"]] = None
    closed_reason: Optional[str] = None
    closed_name: Optional[str] = None
    closed_at: Optional[datetime] = None
    carried: Optional[CarriedOut] = None


class RepairStateOut(BaseModel):
    answer: Optional[Answer] = Field(default=None, description="null = not said; it is never shown as fixed")
    repair: Optional[RepairOut] = None


class RepairListOut(BaseModel):
    items: list[RepairOut]


class RepairAnswerIn(BaseModel):
    answer: Answer
    your_name: str = Field(default="", max_length=120)


class RepairCloseIn(BaseModel):
    how: Literal["replaced", "accepted"]
    reason: str = Field(min_length=1, max_length=500,
                        description="What lasting fix replaced it, or why it is accepted as it is")
    your_name: str = Field(min_length=1, max_length=120)


class CarrySafetyOut(BaseModel):
    answered: bool = Field(description="false until a person chose: the section is never blank")
    none: bool = False
    note: Optional[str] = None
    events: Optional[int] = None
    name: Optional[str] = None
    items: list[CarryItemOut]


class CarryPickOut(BaseModel):
    ref: str
    text: str
    who: str


class CarrySuggestionOut(BaseModel):
    ref: str
    why: Literal["safety", "stops", "due"]


class CarryFixOut(BaseModel):
    source_kind: SourceKind
    source_id: UUID
    text: str
    machine_name: Optional[str] = None
    href: str
    answer: Optional[Answer] = None


class CarryOut(BaseModel):
    kind: HandoverKind
    handover_id: UUID
    line_id: UUID
    signed: bool
    recorded: bool = Field(description="false for a handover signed before this was kept")
    can_edit: bool
    safety: CarrySafetyOut
    picks: list[CarryPickOut]
    suggestions: list[CarrySuggestionOut]
    rule: str = rule.RULE
    temporary: list[CarryItemOut]
    open: list[CarryItemOut]
    repairs: list[CarryFixOut]
    text: str = Field(description="The same in plain words, for copying with the handover")


class CarrySafetyIn(BaseModel):
    none: bool
    note: Optional[str] = Field(default=None, max_length=1000)


class CarryPickIn(BaseModel):
    ref: str = Field(min_length=1, max_length=80)
    who: str = Field(min_length=1, max_length=120)


class CarryIn(BaseModel):
    safety: Optional[CarrySafetyIn] = None
    picks: Optional[list[CarryPickIn]] = Field(default=None, max_length=rule.MAX_PICKS)
    your_name: str = Field(default="", max_length=120)


class CarriedOverOut(BaseModel):
    temporary: list[RepairOut] = Field(description="Temporary repairs older than a week, oldest first")
    open: list[CarryItemOut] = Field(description="Items carried more than five shifts (days with no calendar)")
    calendar: bool


# ---- shared ---------------------------------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(UTC)


def _calendar(s: Any, line_id: UUID) -> Any:
    """The line's own shift calendar, or None: then time is counted in days (a default calendar is not the plant's)."""
    from store import shifts

    from .shifts import _calendar_in, _rules_calendar

    row = shifts.get_calendar(s, line_id)
    return None if row is None else _rules_calendar(_calendar_in(row, line_id))


def _today(cal: Any, now: datetime) -> date:
    try:
        return now.astimezone(ZoneInfo(cal.tz) if cal else UTC).date()
    except Exception:  # noqa: BLE001 - validated on save
        return now.astimezone(UTC).date()


def _carried(cal: Any, opened_at: datetime, as_of: datetime) -> CarriedOut:
    got = rule.carried(cal, opened_at, as_of)
    return CarriedOut(count=got.count, unit=got.unit, since=got.since, since_shift=got.since_shift,
                      text=rule.words(got, as_of))


def _item(i: Any, cal: Any, as_of: datetime, repair_id: Optional[UUID] = None) -> CarryItemOut:
    return CarryItemOut(ref=i.ref, kind=i.kind, text=i.text, machine_id=i.machine_id, machine_name=i.machine_name,
                        href=i.href, safety=i.safety, stops_line=i.stops_line, due_on=i.due_on,
                        carried=_carried(cal, i.opened_at, as_of), repair_id=repair_id)


def _repair_out(r: Any, cal: Any = None, now: Optional[datetime] = None) -> RepairOut:
    return RepairOut(id=r.id, source_kind=r.source_kind, source_id=r.source_id, answer=r.answer, what=r.what,
                     machine_id=r.machine_id, machine_name=r.machine_name, href=r.href, answered_name=r.answered_name,
                     answered_at=r.answered_at, closed_how=r.closed_how, closed_reason=r.closed_reason,
                     closed_name=r.closed_name, closed_at=r.closed_at,
                     carried=_carried(cal, r.answered_at, now) if now and r.open else None)


def _window(s: Any, kind: str, handover_id: UUID) -> tuple[Any, datetime, datetime, str]:
    """(line, start, end, status) of the handover; 404 for another tenant's."""
    if kind == "report":
        from store import shifts

        h = shifts.get_report(s, handover_id)
    else:
        from store import handover

        h = handover.get(s, handover_id)
    return h, h.start_at, h.end_at, h.status


def _safety(kind: str, h: Any, kept: Any, items: list[CarryItemOut]) -> CarrySafetyOut:
    if kind == "report":
        events = h.safety.get("events")
        answered = isinstance(events, int)
        return CarrySafetyOut(answered=answered, none=answered and events == 0, events=events if answered else None,
                              note=h.safety.get("notes"), name=None, items=items)
    answered = kept is not None and kept.safety_none is not None
    return CarrySafetyOut(answered=answered, none=bool(answered and kept.safety_none),
                          note=kept.safety_note if answered else None, name=kept.safety_name if answered else None,
                          items=items)


def _text(out: CarryOut) -> str:
    s = out.safety
    said = ("none reported" if s.none else s.note or (f"{s.events} safety events reported" if s.events else None)
            if s.answered else "not answered")
    lines = ["Safety: " + (said or "not answered"), *[f"- {i.text}" for i in s.items]]
    if out.picks:
        lines += ["", "First hour:", *[f"- {p.text} ({p.who})" for p in out.picks]]
    if out.temporary:
        lines += ["", "Temporary repairs:",
                  *[f"- {_named(i.machine_name, i.text)}: {i.carried.text}" for i in out.temporary]]
    if out.open:
        lines += ["", "Open:", *[f"- {_named(i.machine_name, i.text)}: {i.carried.text}" for i in out.open]]
    if out.repairs:
        lines += ["", "Repairs this shift:",
                  *[f"- {_named(f.machine_name, f.text)} ({f.answer or 'lasting or temporary: not said'})"
                    for f in out.repairs]]
    return "\n".join(lines) + "\n"


def _named(machine: Optional[str], text: str) -> str:
    return f"{machine}: {text}" if machine and not text.startswith(machine) else text


def live_view(s: Any, kind: str, handover_id: UUID, *, now: Optional[datetime] = None) -> CarryOut:
    """The handover's carry as the records are now (a signed one is read from its snapshot instead)."""
    from store import carry, handover, repairs

    now = now or _now()
    h, start, end, status = _window(s, kind, handover_id)
    cal = _calendar(s, h.line_id)
    as_of = min(end, now)
    kept = carry.get(s, kind, handover_id)
    opened = carry.open_items(s, h.line_id, now)
    by_source = {str(r.source_id): r.id for r in repairs.open_temporary(s, line_id=h.line_id)}
    items = [_item(i, cal, as_of, by_source.get(i.ref.split(":", 1)[1]) if i.kind == "repair" else None)
             for i in opened]
    alarms = handover.collect(s, h.line_id, start, end).safety_alarms
    alarm_items = [CarryItemOut(ref=f"alarm:{a.source_id}", kind="alarm", text=a.text[:300], href=a.href, safety=True,
                                carried=_carried(cal, a.at, as_of)) for a in alarms[:5]]
    picks = [CarryPickOut(**p) for p in (kept.picks if kept else [])]
    ranked = rule.suggest([rule.Item(ref=i.ref, safety=i.safety, stops_line=i.stops_line, due_on=i.due_on,
                                     opened_at=i.opened_at) for i in opened]
                          + [rule.Item(ref=f"alarm:{a.source_id}", safety=True, stops_line=False, due_on=None,
                                       opened_at=a.at) for a in alarms[:5]], _today(cal, now))
    fixes = carry.saved_fixes(s, h.line_id, start, min(now, end + FIXES_AFTER))
    said = repairs.answers_for(s, [(f.source_kind, f.source_id) for f in fixes])
    out = CarryOut(
        kind=kind, handover_id=handover_id, line_id=h.line_id, signed=status != "draft", recorded=True,
        can_edit=status == "draft",
        safety=_safety(kind, h, kept, [i for i in items if i.safety] + alarm_items),
        picks=picks, suggestions=[CarrySuggestionOut(ref=x.ref, why=x.why) for x in ranked],
        temporary=[i for i in items if i.kind == "repair"], open=[i for i in items if i.kind != "repair"],
        repairs=[CarryFixOut(source_kind=f.source_kind, source_id=f.source_id, text=f.text, machine_name=f.machine_name,
                             href=f.href, answer=(said[(f.source_kind, f.source_id)].answer
                                                  if (f.source_kind, f.source_id) in said else None)) for f in fixes],
        text="")
    out.text = _text(out)
    return out


def view(s: Any, kind: str, handover_id: UUID) -> CarryOut:
    """What a reader sees: the signed copy of a signed handover, else the records as they are now."""
    from store import carry

    h, _, _, status = _window(s, kind, handover_id)
    if status == "draft":
        return live_view(s, kind, handover_id)
    kept = carry.get(s, kind, handover_id)
    if kept is not None and kept.snapshot is not None:
        return CarryOut(**kept.snapshot)
    return CarryOut(kind=kind, handover_id=handover_id, line_id=h.line_id, signed=True, recorded=False, can_edit=False,
                    safety=_safety(kind, h, kept, []), picks=[], suggestions=[], temporary=[], open=[], repairs=[],
                    text="")


def require_safety(s: Any, handover_id: UUID) -> None:
    """Before signing a handover from live data: a person has answered the safety section."""
    from store import carry
    from store.errors import StoreInvalidInput

    h, _, _, status = _window(s, "handover", handover_id)
    kept = carry.get(s, "handover", handover_id)
    if status == "draft" and (kept is None or kept.safety_none is None):
        raise StoreInvalidInput("Answer the safety section first: “none reported”, or what is reported.",
                                details={"field": "safety"})


def on_signed(s: Any, kind: str, handover_id: UUID) -> None:
    """Freeze the view in the transaction that signed the handover: it keeps what it was signed with."""
    from store import carry

    out = live_view(s, kind, handover_id)
    out.signed, out.can_edit = True, False
    carry.freeze(s, kind, handover_id, out.line_id, out.model_dump(mode="json"))


# ---- routes ---------------------------------------------------------------------------------------------------

@router.get("/repairs/{source_kind}/{source_id}", response_model=RepairStateOut)
def repair_state(source_kind: SourceKind, source_id: UUID, principal=Depends(require("plant:read"))) -> RepairStateOut:
    from store import repairs

    with tenant_db(principal) as s:
        r = repairs.find(s, source_kind, source_id)
        return RepairStateOut(answer=r.answer if r else None, repair=_repair_out(r) if r else None)


@router.put("/repairs/{source_kind}/{source_id}", response_model=RepairStateOut)
def answer_repair(source_kind: SourceKind, source_id: UUID, body: RepairAnswerIn,
                  principal=Depends(require("plant:write"))) -> RepairStateOut:
    from store import repairs

    with tenant_db(principal) as s:
        r = repairs.answer(s, source_kind, source_id, body.answer, name=body.your_name)
        return RepairStateOut(answer=r.answer, repair=_repair_out(r))


@router.post("/repairs/{repair_id}/close", response_model=RepairOut)
def close_repair(repair_id: UUID, body: RepairCloseIn, principal=Depends(require("plant:write"))) -> RepairOut:
    from store import repairs

    with tenant_db(principal) as s:
        return _repair_out(repairs.close(s, repair_id, body.how, reason=body.reason, name=body.your_name))


def _open_repairs(principal: Any, **where: UUID) -> RepairListOut:
    from store import repairs

    now = _now()
    with tenant_db(principal) as s:
        got = repairs.open_temporary(s, **where)
        cals = {line: _calendar(s, line) for line in {r.line_id for r in got if r.line_id}}
        return RepairListOut(items=[_repair_out(r, cals.get(r.line_id), now) for r in got])


@router.get("/lines/{line_id}/repairs", response_model=RepairListOut)
def line_repairs(line_id: UUID, principal=Depends(require("plant:read"))) -> RepairListOut:
    return _open_repairs(principal, line_id=line_id)


@router.get("/machines/{machine_id}/repairs", response_model=RepairListOut)
def machine_repairs(machine_id: UUID, principal=Depends(require("plant:read"))) -> RepairListOut:
    return _open_repairs(principal, machine_id=machine_id)


@router.get("/lines/{line_id}/carried-over", response_model=CarriedOverOut)
def carried_over(line_id: UUID, principal=Depends(require("plant:read"))) -> CarriedOverOut:
    from store import carry, repairs

    now = _now()
    with tenant_db(principal) as s:
        temporary = [r for r in repairs.open_temporary(s, line_id=line_id) if rule.older_than_a_week(r.answered_at, now)]
        cal = _calendar(s, line_id)
        items = [i for i in carry.open_items(s, line_id, now) if i.kind != "repair"
                 and rule.carried_too_long(rule.carried(cal, i.opened_at, now))]
        return CarriedOverOut(temporary=[_repair_out(r, cal, now) for r in temporary],
                              open=[_item(i, cal, now) for i in items], calendar=cal is not None)


@router.get("/handover-carry/{kind}/{handover_id}", response_model=CarryOut)
def get_carry(kind: HandoverKind, handover_id: UUID, principal=Depends(require("plant:read"))) -> CarryOut:
    with tenant_db(principal) as s:
        return view(s, kind, handover_id)


@router.put("/handover-carry/{kind}/{handover_id}", response_model=CarryOut)
def put_carry(kind: HandoverKind, handover_id: UUID, body: CarryIn,
              principal=Depends(require("plant:write"))) -> CarryOut:
    from store import carry
    from store.errors import StoreInvalidTransition

    with tenant_db(principal) as s:
        h, _, _, status = _window(s, kind, handover_id)
        if status != "draft":
            raise StoreInvalidTransition("this handover is signed: it can no longer be changed",
                                         details={"status": status})
        if body.safety is not None:
            if kind == "report":
                raise HTTPException(422, "The shift report keeps the safety answer with its own safety count.")
            carry.set_safety(s, kind, handover_id, h.line_id, none=body.safety.none, note=body.safety.note,
                             name=body.your_name)
        if body.picks is not None:
            now_view = live_view(s, kind, handover_id)
            texts = {i.ref: _named(i.machine_name, i.text)
                     for i in (*now_view.safety.items, *now_view.temporary, *now_view.open)}
            texts.update({p.ref: p.text for p in now_view.picks})       # one picked before may have closed since
            unknown = [p.ref for p in body.picks if p.ref not in texts]
            if unknown:
                raise HTTPException(422, "That is not on this handover any more. Reload and pick again.")
            carry.set_picks(s, kind, handover_id, h.line_id,
                            [{"ref": p.ref, "who": p.who, "text": texts[p.ref]} for p in body.picks])
        return live_view(s, kind, handover_id)


__all__ = ["on_signed", "require_safety", "router", "view"]
