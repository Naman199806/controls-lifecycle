"""A source's clock that is wrong (brief 366): what is said about it, and the correction a person may accept.

GET    /clocks?line_id= | ?machine_id=               per source: the verdict of ``rules.source_clock``, its machines and
                                                     the correction that is on (plant:read)
POST   /connections/{id}/clock-correction            {seconds, from}: add this to the source's times from then on in
                                                     every number (plant:write, audited)
POST   /connections/{id}/clock-correction/end        {at}: the clock was set right at the plant then (plant:write)
DELETE /connections/{id}/clock-correction            undo, in one step (plant:write)

A correction changes how numbers are worked out, never a stored value: stops are moved in place (so the reasons people
gave stay) and worked out again from the values with their times corrected. Signed handovers and published reports are
kept copies and do not change. Read-only toward plant systems: no clock is ever set.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from rules import source_clock as rule

from .. import source_clock as sck
from ..db import tenant_db
from ..deps import require
from . import connections

router = APIRouter(tags=["connections"])


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


def _clocks() -> Any:
    from store import source_clock
    return source_clock


class CorrectionOut(BaseModel):
    seconds: float = Field(description="Added to the source's own times; positive when its clock is behind")
    from_ts: datetime
    until_ts: Optional[datetime] = None
    accepted_at: datetime


class ClockMachine(BaseModel):
    id: UUID
    name: str


class ClockOut(BaseModel):
    connection_id: UUID
    line_id: UUID
    label: str
    verdict: Literal["ok", "behind", "ahead", "jumping", "cannot_tell"]
    offset_s: Optional[float] = Field(description="Received minus the value's own time: positive when behind")
    reason: Optional[str] = Field(description="Why it cannot be told: older_collector, history, too_few, uneven, "
                                              "collector_time or not_heard")
    hint: Optional[str] = Field(description="zone_or_dst: the difference is about whole hours")
    measured_at: Optional[datetime]
    machines: list[ClockMachine]
    correction: Optional[CorrectionOut]
    residual_s: Optional[float] = Field(description="What the numbers are still off by: the measured difference less "
                                                    "the correction that applies now")


class ClocksOut(BaseModel):
    items: list[ClockOut]


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: float = Field(allow_inf_nan=False)
    from_ts: AwareDatetime = Field(alias="from")


class EndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    at: AwareDatetime


def _out(c: Any) -> ClockOut:
    state = c.clock or {}
    verdict = state.get("verdict") or "cannot_tell"
    offset = state.get("offset_s")
    fix = c.correction
    residual = None
    if offset is not None:
        residual = offset - (fix.seconds if fix is not None and fix.until_ts is None else 0.0)
    return ClockOut(
        connection_id=c.connection_id, line_id=c.line_id, label=c.label, verdict=verdict, offset_s=offset,
        reason=state.get("reason") or (None if c.clock else "not_heard"), hint=state.get("hint"),
        measured_at=state.get("measured_at"), machines=[ClockMachine(id=i, name=n) for i, n in c.machines],
        correction=None if fix is None else CorrectionOut(seconds=fix.seconds, from_ts=fix.from_ts,
                                                          until_ts=fix.until_ts, accepted_at=fix.accepted_at),
        residual_s=residual)


def _one(s: Any, conn: Any) -> ClockOut:
    return next(_out(c) for c in _clocks().clocks(s, line_id=conn.line_id) if c.connection_id == conn.id)


def _reapply(s: Any, conn: Any, old: Optional[rule.Correction], new: Optional[rule.Correction]) -> None:
    """Move the stops from the old corrected times to the new ones, then work the numbers out again. Nothing is paged
    and no incident is opened: these are the same stops."""
    st = connections._store()
    either = new or old
    assert either is not None
    edge = either.from_ts
    for fix in (old, new):
        if fix is not None:
            edge = min(edge, fix.from_ts, fix.apply(fix.from_ts))

    def moved(shown: datetime) -> datetime:
        own = shown if old is None else old.invert(shown)
        return own if new is None else new.apply(own)

    held_from = None                                   # in the times the stops show now (brief 376)
    if getattr(conn, "raw_removed_before", None) is not None:
        held_from = conn.raw_removed_before if old is None else old.apply(conn.raw_removed_before)
    st.move_stops(s, conn.id, edge, moved, not_before=held_from)
    connections._changeovers().redo(s, conn.line_id, edge)          # also for a connection that is off (brief 380)
    newest = st.last_signal_at(s, conn.id)
    if conn.status != "on" or newest is None:
        return
    reach = timedelta(seconds=abs(either.seconds))
    first = edge - reach
    held = st.signals_between(s, conn.id, first, newest + timedelta(microseconds=1))
    if held:
        connections._rebuild(st, s, conn, held[0].ts, newest, in_order=True)


@router.get("/clocks", response_model=ClocksOut)
def clocks(line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
           principal=Depends(require("plant:read"))) -> ClocksOut:
    with tenant_db(principal) as s:
        return ClocksOut(items=[_out(c) for c in _clocks().clocks(s, line_id=line_id, machine_id=machine_id)])


@router.post("/connections/{connection_id}/clock-correction", response_model=ClockOut, status_code=201)
def accept(connection_id: UUID, body: CorrectionIn, principal=Depends(require("plant:write"))) -> ClockOut:
    try:
        rule.check_correction(body.seconds, body.from_ts, now=_now())
    except ValueError as e:
        raise connections._bad(str(e), field="seconds") from e
    with tenant_db(principal) as s:
        conn = connections._store().get(s, connection_id)
        row = _clocks().accept(s, connection_id, body.seconds, body.from_ts)
        _reapply(s, conn, None, sck.of(row))
        return _one(s, conn)


@router.post("/connections/{connection_id}/clock-correction/end", response_model=ClockOut)
def end(connection_id: UUID, body: EndIn, principal=Depends(require("plant:write"))) -> ClockOut:
    if body.at > _now() + timedelta(minutes=5):
        raise connections._bad("the clock cannot have been set right in the future", field="at")
    with tenant_db(principal) as s:
        conn = connections._store().get(s, connection_id)
        old = sck.of(_clocks().active(s, connection_id))
        row = _clocks().end(s, connection_id, body.at)
        _reapply(s, conn, old, sck.of(row))
        return _one(s, conn)


@router.delete("/connections/{connection_id}/clock-correction", response_model=ClockOut)
def undo(connection_id: UUID, principal=Depends(require("plant:write"))) -> ClockOut:
    with tenant_db(principal) as s:
        conn = connections._store().get(s, connection_id)
        row = _clocks().undo(s, connection_id)
        _reapply(s, conn, sck.of(row), None)
        return _one(s, conn)


__all__ = ["router"]
