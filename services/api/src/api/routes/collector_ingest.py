"""Live data uploads from on-prem collectors (brief 85: OPC UA; brief 86: MQTT).

POST /collector/samples   tag values for one machine -> tag_reading (parameter auto-created by tag name)
POST /collector/events    machine state changes -> downtime_event (stopped/faulted open one, running closes it)
GET  /collector/sources   live sources with their tags, last_seen and newest state (settings page)

Auth: an API key with scope `ingest:write` for the uploads (`plant:read` to list). Each call carries at most
5000 samples / events; values are finite numbers and timestamps carry a UTC offset. Dedupe is on
(parameter, ts): a collector resend is counted as duplicates, never stored twice. Samples feed brief 77's
SPC on its next evaluation; closed stops feed brief 75's KPIs. Read-only toward plant systems: the
collector only reads from OPC UA servers and MQTT brokers, and nothing here writes back to them.
"""
from __future__ import annotations

import logging

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .. import key_lines
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["collector"])

MAX_SAMPLES = 5_000
MAX_EVENTS = 5_000

Source = Literal["opcua", "mqtt"]
State = Literal["running", "stopped", "faulted", "idle"]


# ---- schemas ----------------------------------------------------------------------------------

class SampleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tag: str = Field(min_length=1, max_length=200)
    ts: AwareDatetime
    value: float = Field(allow_inf_nan=False)
    unit: Optional[str] = Field(default=None, max_length=40)


class SamplesIn(BaseModel):
    source: Source
    machine_id: UUID
    samples: list[SampleIn] = Field(max_length=MAX_SAMPLES)
    late: bool = False             # the collector is replaying its buffer after an outage (brief 283): late but valid


class StateEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["state"] = "state"
    state: State
    ts: AwareDatetime
    reason_code: Optional[str] = Field(default=None, max_length=100)
    reason_text: Optional[str] = Field(default=None, max_length=500)


class EventsIn(BaseModel):
    source: Source
    machine_id: UUID
    events: list[StateEventIn] = Field(max_length=MAX_EVENTS)


class ParameterRef(BaseModel):
    tag: str
    parameter_id: UUID


class SamplesOut(BaseModel):
    source_id: UUID
    received: int
    accepted: int
    duplicates: int
    parameters: list[ParameterRef]
    last_seen: Optional[datetime]


class EventsOut(BaseModel):
    source_id: UUID
    received: int
    opened: int
    closed: int
    ignored: int
    state: Optional[State]
    last_seen: Optional[datetime]


class TagOut(BaseModel):
    tag: str
    unit: Optional[str]


class LiveSourceOut(BaseModel):
    id: UUID
    kind: Source
    machine_id: UUID
    tags: list[TagOut]
    last_seen: Optional[datetime]
    sample_count: int
    event_count: int
    state: Optional[State]
    state_since: Optional[datetime]
    state_reason_code: Optional[str]
    state_reason_text: Optional[str]


class LiveSourcePage(BaseModel):
    items: list[LiveSourceOut]
    next_cursor: Optional[str] = None


# ---- routes -----------------------------------------------------------------------------------

@router.post("/collector/samples", response_model=SamplesOut)
async def upload_samples(body: SamplesIn, principal=Depends(require("ingest:write"))) -> SamplesOut:
    return await run_in_threadpool(_samples_sync, principal, body)


def _samples_sync(principal, body: SamplesIn) -> SamplesOut:
    from store import live

    items = [live.SampleIn(tag=x.tag, ts=x.ts, value=x.value, unit=x.unit) for x in body.samples]
    if body.late:
        from store import timeseries

        with tenant_db(principal) as s:
            key_lines.machine(s, principal, body.machine_id)
            key_lines.sent_for_machine(s, principal, body.machine_id)
            b = timeseries.backfill_samples(s, body.source, body.machine_id, items)
        return SamplesOut(source_id=b.source_id, received=b.received, accepted=b.inserted,
                          duplicates=b.duplicates + b.expired, last_seen=None,
                          parameters=[ParameterRef(tag=t, parameter_id=p) for t, p in sorted((b.parameters or {}).items())])
    with tenant_db(principal) as s:
        key_lines.machine(s, principal, body.machine_id)
        res = live.save_samples(s, body.source, body.machine_id, items)
        key_lines.sent_for_machine(s, principal, body.machine_id)
    return SamplesOut(source_id=res.source_id, received=res.received, accepted=res.accepted,
                      duplicates=res.duplicates, last_seen=res.last_seen,
                      parameters=[ParameterRef(tag=t, parameter_id=p) for t, p in sorted(res.parameters.items())])


def _auto_open_incidents(s, machine_id, items) -> None:
    """Brief 91: a new fault may open an incident (per-machine setting). Best effort: never fails the upload."""
    import contextlib

    try:
        from store import alarm_maps
        conn = getattr(s, "conn", None)
        # a savepoint, so a failed auto-open cannot abort the transaction holding the saved state events
        with (conn.begin_nested() if conn is not None and hasattr(conn, "begin_nested") else contextlib.nullcontext()):
            alarm_maps.on_live_events(s, machine_id, items)
    except Exception:  # noqa: BLE001 - the state events are already saved; log and carry on
        logging.getLogger(__name__).warning("auto-open incident skipped", exc_info=True)


@router.post("/collector/events", response_model=EventsOut)
async def upload_events(body: EventsIn, principal=Depends(require("ingest:write"))) -> EventsOut:
    return await run_in_threadpool(_events_sync, principal, body)


def _events_sync(principal, body: EventsIn) -> EventsOut:
    from store import live

    items = [live.StateEventIn(state=e.state, ts=e.ts, reason_code=e.reason_code, reason_text=e.reason_text)
             for e in body.events]
    with tenant_db(principal) as s:
        key_lines.machine(s, principal, body.machine_id)
        res = live.save_events(s, body.source, body.machine_id, items)
        key_lines.sent_for_machine(s, principal, body.machine_id)
        _auto_open_incidents(s, body.machine_id, items)
    return EventsOut(source_id=res.source_id, received=res.received, opened=res.opened, closed=res.closed,
                     ignored=res.ignored, state=res.state, last_seen=res.last_seen)


@router.get("/collector/sources", response_model=LiveSourcePage)
async def list_sources(machine_id: Optional[UUID] = None, cursor: Optional[str] = None,
                       limit: Optional[int] = Query(default=None, ge=1, le=500),
                       principal=Depends(require("plant:read"))) -> LiveSourcePage:
    return await run_in_threadpool(_sources_sync, principal, machine_id, cursor, limit)


def _sources_sync(principal, machine_id, cursor, limit) -> LiveSourcePage:
    from store import live

    with tenant_db(principal) as s:
        page = live.list_sources(s, machine_id=machine_id, cursor=cursor, limit=limit)
    return LiveSourcePage(next_cursor=page.next_cursor, items=[LiveSourceOut(
        id=x.id, kind=x.kind, machine_id=x.machine_id, last_seen=x.last_seen, sample_count=x.sample_count,
        event_count=x.event_count, state=x.state, state_since=x.state_since,
        state_reason_code=x.state_reason_code, state_reason_text=x.state_reason_text,
        tags=[TagOut(tag=t, unit=u) for t, u in sorted(x.tag_map.items())]) for x in page.items])
