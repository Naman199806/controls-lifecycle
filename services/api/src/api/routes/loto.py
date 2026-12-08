"""Lockout/tagout records (brief 101). A digital LOTO log: it records what people did. It never controls,
energises, isolates or signals equipment, and nothing here talks to a PLC, robot or MES.

GET  /machines/{machine_id}/loto/template    energy sources of the machine     PUT ... (replace)
POST /machines/{machine_id}/loto             record a lockout (sources from the template unless given)
GET  /machines/{machine_id}/loto             the machine's LOTO records (newest first)
GET  /lines/{line_id}/loto                   one line's LOTO records (line-first)
GET  /loto/{record_id}                       one record (the web page prints it)
POST /loto/{record_id}/verify                zero-energy verification: what was checked
POST /loto/{record_id}/release               locks removed (from "locked" a note is required)
GET  /incidents/{incident_id}/loto           does this incident need a LOTO record? + its records

"Needs LOTO" is a fixed keyword rule over the incident's events and actions (:func:`hands_on_steps`), citing
OSHA 29 CFR 1910.147: hands-on servicing where unexpected energisation could hurt someone. It prompts a
person; it never blocks or approves work.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["loto"])

EnergyKind = Literal["electrical", "pneumatic", "hydraulic", "mechanical", "gravity", "thermal", "chemical",
                     "stored_electrical", "radiation", "other"]
LotoStatus = Literal["locked", "verified", "released"]

RULE_ID = "loto.hands_on.v1"
RULE_SOURCE = ("OSHA 29 CFR 1910.147 (control of hazardous energy): servicing and maintenance where unexpected "
               "energization or release of stored energy could cause injury")

# Hands-on work on a machine: words a technician writes when they put hands, tools or body inside it.
_HANDS_ON = re.compile(
    r"\b(replac\w*|chang(e|ed|ing) (the )?\w+|swap\w*|adjust\w*|clean\w*|clear\w* (the )?(jam|blockage)|unjam\w*|"
    r"remov\w*|open\w* (the )?(guard|panel|door|cover|cabinet|enclosure)|tighten\w*|loosen\w*|lubricat\w*|"
    r"greas\w*|realign\w*|re-?align\w*|rewir\w*|re-?terminat\w*|wiring|fit(ted|ting)? (a |the |new )?\w+|"
    r"install\w*|dismantl\w*|disassembl\w*|repair\w*|weld\w*|reach\w* (in|into|inside)|bypass\w*)\b",
    re.IGNORECASE)
_HANDS_ON_KINDS = frozenset({"part_used"})     # fitting a part is hands-on whatever the text says


# ---- the rule (pure) ------------------------------------------------------------------------------------

class LotoHandsOnStep(BaseModel):
    source: str = Field(description="event:<kind> or action:<kind>")
    text: str
    matched: str


def hands_on_steps(items: list[tuple[str, str, str]]) -> list[LotoHandsOnStep]:
    """``items`` = (source, kind, text). Returns the steps that are hands-on work, in order."""
    out: list[LotoHandsOnStep] = []
    for source, kind, text in items:
        m = _HANDS_ON.search(text or "")
        if kind in _HANDS_ON_KINDS or m:
            out.append(LotoHandsOnStep(source=source, text=(text or "")[:300],
                                   matched=m.group(0).lower() if m else kind))
    return out


# ---- schemas --------------------------------------------------------------------------------------------

class LotoEnergySource(BaseModel):
    kind: EnergyKind
    label: str = Field(min_length=1, max_length=200)
    isolation_point: str = Field(min_length=1, max_length=200)
    method: str = Field(default="", max_length=500)


class LotoLock(BaseModel):
    person: str = Field(min_length=1, max_length=200)
    lock_no: str = Field(min_length=1, max_length=50)


class LotoTemplateIn(BaseModel):
    energy_sources: list[LotoEnergySource] = Field(min_length=1, max_length=50)
    note: Optional[str] = Field(default=None, max_length=2000)


class LotoTemplateOut(BaseModel):
    machine_id: UUID
    exists: bool
    energy_sources: list[LotoEnergySource]
    note: Optional[str] = None
    updated_by: Optional[UUID] = None
    updated_at: Optional[datetime] = None


class LotoLockIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    locks: list[LotoLock] = Field(min_length=1, max_length=50)
    energy_sources: Optional[list[LotoEnergySource]] = Field(default=None, max_length=50,
                                                              description="Default: the machine's template")
    incident_id: Optional[UUID] = None


class LotoNoteIn(BaseModel):
    note: str = Field(default="", max_length=1000)


class LotoRecordOut(BaseModel):
    id: UUID
    machine_id: UUID
    line_id: Optional[UUID]
    incident_id: Optional[UUID]
    reason: str
    energy_sources: list[LotoEnergySource]
    locks: list[LotoLock]
    status: LotoStatus
    locked_by: Optional[UUID]
    locked_at: datetime
    verified_by: Optional[UUID]
    verified_at: Optional[datetime]
    verification_note: Optional[str]
    released_by: Optional[UUID]
    released_at: Optional[datetime]
    release_note: Optional[str]
    controls_equipment: Literal[False] = False


class LotoPage(BaseModel):
    items: list[LotoRecordOut]
    next_cursor: Optional[str] = None


class LotoPrompt(BaseModel):
    needed: bool = Field(description="Hands-on steps and no LOTO record for this incident yet")
    hands_on: list[LotoHandsOnStep]
    open_records: int
    rule: str = RULE_ID
    source: str = RULE_SOURCE


class IncidentLotoOut(BaseModel):
    incident_id: UUID
    machine_id: Optional[UUID]
    prompt: LotoPrompt
    records: list[LotoRecordOut]


# ---- helpers --------------------------------------------------------------------------------------------

def _src(e) -> LotoEnergySource:
    return LotoEnergySource(kind=e.kind, label=e.label, isolation_point=e.isolation_point, method=e.method)


def _out(r) -> LotoRecordOut:
    return LotoRecordOut(
        id=r.id, machine_id=r.machine_id, line_id=r.line_id, incident_id=r.incident_id, reason=r.reason,
        energy_sources=[_src(e) for e in r.energy_sources],
        locks=[LotoLock(person=k.person, lock_no=k.lock_no) for k in r.locks], status=r.status,
        locked_by=r.locked_by, locked_at=r.locked_at, verified_by=r.verified_by, verified_at=r.verified_at,
        verification_note=r.verification_note, released_by=r.released_by, released_at=r.released_at,
        release_note=r.release_note)


def _sources_in(items: list[LotoEnergySource]):
    from store import audit

    return [audit.EnergySourceIn(kind=e.kind, label=e.label, isolation_point=e.isolation_point, method=e.method)
            for e in items]


def _page(p) -> LotoPage:
    return LotoPage(items=[_out(r) for r in p.items], next_cursor=p.next_cursor)


# ---- routes ---------------------------------------------------------------------------------------------

@router.get("/machines/{machine_id}/loto/template", response_model=LotoTemplateOut)
def get_template(machine_id: UUID, principal=Depends(require("plant:read"))) -> LotoTemplateOut:
    from store import audit, machines

    with tenant_db(principal) as s:
        machines.get(s, machine_id)
        t = audit.get_template(s, machine_id)
    if t is None:
        return LotoTemplateOut(machine_id=machine_id, exists=False, energy_sources=[])
    return LotoTemplateOut(machine_id=machine_id, exists=True, energy_sources=[_src(e) for e in t.energy_sources],
                       note=t.note, updated_by=t.updated_by, updated_at=t.updated_at)


@router.put("/machines/{machine_id}/loto/template", response_model=LotoTemplateOut)
def put_template(machine_id: UUID, body: LotoTemplateIn, principal=Depends(require("plant:write"))) -> LotoTemplateOut:
    from store import audit

    with tenant_db(principal) as s:
        t = audit.put_template(s, machine_id, _sources_in(body.energy_sources), note=body.note)
    return LotoTemplateOut(machine_id=machine_id, exists=True, energy_sources=[_src(e) for e in t.energy_sources],
                       note=t.note, updated_by=t.updated_by, updated_at=t.updated_at)


@router.post("/machines/{machine_id}/loto", response_model=LotoRecordOut, status_code=201)
def lock(machine_id: UUID, body: LotoLockIn, principal=Depends(require("plant:write"))) -> LotoRecordOut:
    from store import audit

    with tenant_db(principal) as s:
        r = audit.lock(s, machine_id, body.reason,
                       locks=[audit.LockIn(k.person, k.lock_no) for k in body.locks],
                       energy_sources=None if body.energy_sources is None else _sources_in(body.energy_sources),
                       incident_id=body.incident_id)
    return _out(r)


@router.get("/machines/{machine_id}/loto", response_model=LotoPage)
def machine_records(machine_id: UUID, status: Optional[LotoStatus] = None, cursor: Optional[str] = None,
                    limit: int = Query(default=50, ge=1, le=500),
                    principal=Depends(require("plant:read"))) -> LotoPage:
    from store import audit, machines

    with tenant_db(principal) as s:
        machines.get(s, machine_id)
        return _page(audit.list_records(s, machine_id=machine_id, status=status, cursor=cursor, limit=limit))


@router.get("/lines/{line_id}/loto", response_model=LotoPage)
def line_records(line_id: UUID, status: Optional[LotoStatus] = None, machine_id: Optional[UUID] = None,
                 cursor: Optional[str] = None, limit: int = Query(default=50, ge=1, le=500),
                 principal=Depends(require("plant:read"))) -> LotoPage:
    from store import audit, lines

    with tenant_db(principal) as s:
        lines.get(s, line_id)
        return _page(audit.list_records(s, line_id=line_id, machine_id=machine_id, status=status, cursor=cursor,
                                        limit=limit))


@router.get("/loto/{record_id}", response_model=LotoRecordOut)
def get_record(record_id: UUID, principal=Depends(require("plant:read"))) -> LotoRecordOut:
    from store import audit

    with tenant_db(principal) as s:
        return _out(audit.get_record(s, record_id))


@router.post("/loto/{record_id}/verify", response_model=LotoRecordOut)
def verify(record_id: UUID, body: LotoNoteIn, principal=Depends(require("plant:write"))) -> LotoRecordOut:
    from store import audit

    with tenant_db(principal) as s:
        return _out(audit.verify(s, record_id, body.note))


@router.post("/loto/{record_id}/release", response_model=LotoRecordOut)
def release(record_id: UUID, body: LotoNoteIn, principal=Depends(require("plant:write"))) -> LotoRecordOut:
    from store import audit

    with tenant_db(principal) as s:
        return _out(audit.release(s, record_id, body.note))


@router.get("/incidents/{incident_id}/loto", response_model=IncidentLotoOut)
def incident_loto(incident_id: UUID, principal=Depends(require("plant:read"))) -> IncidentLotoOut:
    from store import audit, incidents

    with tenant_db(principal) as s:
        inc = incidents.get(s, incident_id)
        events = incidents.list_events(s, incident_id)
        actions = incidents.list_actions(s, incident_id)
        records = audit.list_records(s, incident_id=incident_id, limit=100).items
    superseded = {e.id for e in events if e.superseded_by is not None}
    items = [(f"event:{e.kind}", e.kind, e.text) for e in events if e.id not in superseded]
    items += [(f"action:{a.kind}", a.kind, a.title) for a in actions if a.status != "cancelled"]
    steps = hands_on_steps(items)
    open_n = sum(1 for r in records if r.status in ("locked", "verified"))
    return IncidentLotoOut(incident_id=incident_id, machine_id=inc.machine_id,
                           prompt=LotoPrompt(needed=bool(steps) and not records, hands_on=steps,
                                             open_records=open_n),
                           records=[_out(r) for r in records])
