"""Shift handover that writes itself (brief 289), per line.

POST /lines/{line_id}/handovers                  build (or rebuild) the draft for a shift from its own records
GET  /lines/{line_id}/handovers                  the line's handovers, newest first (q search, status, cursor paged)
GET  /lines/{line_id}/handovers/waiting          signed and not acknowledged, with minutes waiting and overdue (30 min)
GET  /handovers/{id}                             one handover
PATCH /handovers/{id}                            the outgoing lead edits the note / the spoken note's transcript (draft)
POST /handovers/{id}/sign                        the outgoing lead signs (content frozen)
POST /handovers/{id}/acknowledge                 the incoming lead acknowledges (not the signer)
GET  /handovers/{id}/text                        plain text for sharing and the weekly review

The rules that pick what goes in live in ``store.handover`` (still down, safety-tagged alarms, top 3 losses, open work
orders, fixes). Every item cites its source and links to it. No model writes anything here. Read-only toward the plant.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from .. import downtime as downtime_api
from . import carry as carry_api
from ..db import tenant_db
from ..deps import require
from ..schemas.not_read import NotReadOut

router = APIRouter(tags=["handover"])

Status = Literal["draft", "signed", "acknowledged"]
Kind = Literal["down", "safety", "loss", "work_order", "fix"]
RULE = ("Picked by fixed rules: anything still down, safety alarms first, the top 3 losses, open work orders and "
        "fixes. Each line links to its source. No AI wrote this.")


class HandoverItemOut(BaseModel):
    kind: Kind
    rank: int
    text: str
    minutes: Optional[float]
    safety: bool
    source_kind: str
    source_id: str
    href: str
    machine_id: Optional[str] = Field(default=None, description="The record's machine, for the area filter")


class ShiftHandoverOut(BaseModel):
    id: UUID
    line_id: UUID
    href: str
    shift_name: str
    start_at: datetime
    end_at: datetime
    status: Status
    summary: str
    numbers: dict[str, Any]
    items: list[HandoverItemOut]
    lead_note: Optional[str]
    voice_note: Optional[str]
    signed_name: Optional[str]
    signed_at: Optional[datetime]
    acknowledged_name: Optional[str]
    acknowledged_at: Optional[datetime]
    rule: str = RULE
    not_read: Optional[NotReadOut] = Field(default=None, description="What of the shift was not read; null = nothing")
    can_edit: bool
    can_sign: bool
    can_acknowledge: bool


class ShiftHandoverPage(BaseModel):
    items: list[ShiftHandoverOut]
    next_cursor: Optional[str]


class HandoverWaitingOut(BaseModel):
    id: UUID
    href: str
    shift_name: str
    signed_name: Optional[str]
    signed_at: datetime
    minutes_waiting: int
    overdue: bool


class HandoverDraftIn(BaseModel):
    shift_name: str = Field(min_length=1, max_length=40)
    start_at: datetime
    end_at: datetime


class HandoverNotesIn(BaseModel):
    lead_note: Optional[str] = Field(default=None, max_length=4000)
    voice_note: Optional[str] = Field(default=None, max_length=4000, description="Transcript of the spoken note")


class HandoverTextOut(BaseModel):
    text: str


class HandoverNameIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


def _machines(s: Any, items: list[Any]) -> dict[tuple[str, str], str]:
    from store import line_areas

    return line_areas.source_machines(s, [(i.source_kind, i.source_id) for h in items for i in h.items])


def _out(h: Any, principal: Any, machines: Optional[dict] = None) -> ShiftHandoverOut:
    me = str(principal.user_id)
    return ShiftHandoverOut(
        id=h.id, line_id=h.line_id, href=f"/lines/{h.line_id}/handover?id={h.id}", shift_name=h.shift_name,
        start_at=h.start_at, end_at=h.end_at, status=h.status, summary=h.summary, not_read=getattr(h, "not_read", None),
        numbers={k: v for k, v in h.numbers.items() if k != "not_read"},
        items=[HandoverItemOut(**i.__dict__, machine_id=(machines or {}).get((i.source_kind, i.source_id))) for i in h.items], lead_note=h.lead_note, voice_note=h.voice_note,
        signed_name=h.signed_name, signed_at=h.signed_at, acknowledged_name=h.acknowledged_name,
        acknowledged_at=h.acknowledged_at, can_edit=h.status == "draft", can_sign=h.status == "draft",
        can_acknowledge=h.status == "signed" and (h.signed_by is None or str(h.signed_by) != me))


@router.post("/lines/{line_id}/handovers", response_model=ShiftHandoverOut)
def build_handover(line_id: UUID, body: HandoverDraftIn, principal=Depends(require("plant:write"))) -> ShiftHandoverOut:
    from store import handover

    with tenant_db(principal) as s:
        start, end = (x if x.tzinfo else x.replace(tzinfo=timezone.utc) for x in (body.start_at, body.end_at))
        down = downtime_api.of_line(s, line_id, start, end) if end > start else None
        h = handover.build_draft(s, line_id, shift_name=body.shift_name, start_at=body.start_at, end_at=body.end_at,
                                 downtime=down)
        return _out(h, principal, _machines(s, [h]))


@router.get("/lines/{line_id}/handovers", response_model=ShiftHandoverPage)
def list_handovers(line_id: UUID, q: Optional[str] = Query(default=None, max_length=200),
                   status: Optional[Status] = None, cursor: Optional[str] = None,
                   limit: int = Query(default=20, ge=1, le=100),
                   principal=Depends(require("plant:read"))) -> ShiftHandoverPage:
    from store import handover

    with tenant_db(principal) as s:
        p = handover.search(s, line_id, q=q, status=status, cursor=cursor, limit=limit)
        machines = _machines(s, p.items)
        return ShiftHandoverPage(items=[_out(h, principal, machines) for h in p.items], next_cursor=p.next_cursor)


@router.get("/lines/{line_id}/handovers/waiting", response_model=list[HandoverWaitingOut])
def waiting_handovers(line_id: UUID, principal=Depends(require("plant:read"))) -> list[HandoverWaitingOut]:
    from store import handover

    with tenant_db(principal) as s:
        return [HandoverWaitingOut(id=w.id, href=f"/lines/{w.line_id}/handover?id={w.id}", shift_name=w.shift_name,
                           signed_name=w.signed_name, signed_at=w.signed_at, minutes_waiting=w.minutes_waiting,
                           overdue=w.overdue) for w in handover.waiting(s, line_id)]


@router.get("/handovers/{handover_id}", response_model=ShiftHandoverOut)
def get_handover(handover_id: UUID, principal=Depends(require("plant:read"))) -> ShiftHandoverOut:
    from store import handover

    with tenant_db(principal) as s:
        h = handover.get(s, handover_id)
        return _out(h, principal, _machines(s, [h]))


@router.patch("/handovers/{handover_id}", response_model=ShiftHandoverOut)
def edit_handover(handover_id: UUID, body: HandoverNotesIn, principal=Depends(require("plant:write"))) -> ShiftHandoverOut:
    from store import handover

    with tenant_db(principal) as s:
        h = handover.update_notes(s, handover_id, lead_note=body.lead_note, voice_note=body.voice_note)
        return _out(h, principal, _machines(s, [h]))


@router.post("/handovers/{handover_id}/sign", response_model=ShiftHandoverOut)
def sign_handover(handover_id: UUID, body: HandoverNameIn, principal=Depends(require("plant:write"))) -> ShiftHandoverOut:
    from store import handover

    with tenant_db(principal) as s:
        carry_api.require_safety(s, handover_id)
        h = handover.sign(s, handover_id, body.name)
        carry_api.on_signed(s, "handover", handover_id)
        return _out(h, principal, _machines(s, [h]))


@router.post("/handovers/{handover_id}/acknowledge", response_model=ShiftHandoverOut)
def acknowledge_handover(handover_id: UUID, body: HandoverNameIn, principal=Depends(require("plant:write"))) -> ShiftHandoverOut:
    from store import handover

    with tenant_db(principal) as s:
        h = handover.acknowledge(s, handover_id, body.name)
        return _out(h, principal, _machines(s, [h]))


@router.get("/handovers/{handover_id}/text", response_model=HandoverTextOut)
def handover_text(handover_id: UUID, principal=Depends(require("plant:read"))) -> HandoverTextOut:
    from store import handover

    with tenant_db(principal) as s:
        text = handover.to_text(handover.get(s, handover_id))
        return HandoverTextOut(text=f"{text}\n{carry_api.view(s, 'handover', handover_id).text}")
