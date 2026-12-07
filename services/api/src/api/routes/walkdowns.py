"""Mobile walkdowns: a person checks a machine's cabinets and records what is really there.

Observations are stored apart from imported PLC data (they never overwrite `device`) and carry
provenance (who, when, which walkdown). Observation ids come from the client, so an offline
queue can retry a batch safely: ids already stored come back as `duplicates`.
Nothing here decides compatibility or whether a part is safe to install.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["walkdowns"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_BATCH = 200  # same as store.walkdowns.MAX_BATCH

ObservationKind = Literal["confirm", "wrong_part", "missing", "add_device", "spares", "note", "nameplate"]
ObservationOrigin = Literal["person", "nameplate_ai"]


class WalkdownStart(BaseModel):
    id: Optional[UUID] = Field(None, description="Client-generated id; retrying with it returns the same walkdown.")


class WalkdownOut(BaseModel):
    id: str
    machine_id: str
    status: Literal["open", "finished"]
    started_by: Optional[str] = None
    started_at: datetime
    finished_at: Optional[datetime] = None
    observation_count: int = 0


class WalkdownPage(BaseModel):
    items: list[WalkdownOut]
    next_cursor: Optional[str] = None


class ObservationIn(BaseModel):
    id: UUID = Field(description="Client-generated id (idempotency key).")
    kind: ObservationKind
    observed_at: datetime
    device_id: Optional[UUID] = None
    seen_catalog_number: Optional[str] = Field(None, max_length=120)
    device_name: Optional[str] = Field(None, max_length=200)
    cabinet: Optional[str] = Field(None, max_length=200)
    spares_on_shelf: Optional[int] = Field(None, ge=0, le=100_000)
    note: Optional[str] = Field(None, max_length=2000)
    origin: ObservationOrigin = "person"
    confidence: Optional[float] = Field(None, ge=0, le=1)


class ObservationBatch(BaseModel):
    observations: list[ObservationIn] = Field(max_length=MAX_BATCH)


class RecordOut(BaseModel):
    accepted: list[str]
    duplicates: list[str]


class ObservationOut(BaseModel):
    id: str
    walkdown_id: str
    kind: ObservationKind
    origin: ObservationOrigin
    device_id: Optional[str] = None
    seen_catalog_number: Optional[str] = None
    seen_catalog_base: Optional[str] = None
    seen_series: Optional[str] = None
    device_name: Optional[str] = None
    cabinet: Optional[str] = None
    spares_on_shelf: Optional[int] = None
    note: Optional[str] = None
    confidence: Optional[float] = None
    observed_by: Optional[str] = None
    observed_at: datetime
    recorded_at: datetime


class ObservationPage(BaseModel):
    items: list[ObservationOut]
    next_cursor: Optional[str] = None


def _s(v) -> Optional[str]:
    return None if v is None else str(v)


def walkdown_out(w) -> WalkdownOut:
    return WalkdownOut(id=str(w.id), machine_id=str(w.machine_id), status=w.status,
                       started_by=_s(w.started_by), started_at=w.started_at, finished_at=w.finished_at,
                       observation_count=w.observation_count)


def observation_out(o) -> ObservationOut:
    return ObservationOut(
        id=str(o.id), walkdown_id=str(o.walkdown_id), kind=o.kind, origin=o.origin, device_id=_s(o.device_id),
        seen_catalog_number=o.seen_catalog_number, seen_catalog_base=o.seen_catalog_base,
        seen_series=o.seen_series, device_name=o.device_name, cabinet=o.cabinet,
        spares_on_shelf=o.spares_on_shelf, note=o.note, confidence=o.confidence,
        observed_by=_s(o.observed_by), observed_at=o.observed_at, recorded_at=o.recorded_at,
    )


@router.post("/machines/{machine_id}/walkdowns", status_code=201, response_model=WalkdownOut)
def start_walkdown(machine_id: UUID, body: WalkdownStart,
                   principal=Depends(require("plant:write"))) -> WalkdownOut:
    from store import walkdowns

    with tenant_db(principal) as s:
        return walkdown_out(walkdowns.start(s, machine_id, walkdown_id=body.id))


@router.get("/walkdowns", response_model=WalkdownPage)
def list_walkdowns(
    machine_id: Optional[UUID] = None,
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("plant:read")),
) -> WalkdownPage:
    from store import walkdowns

    with tenant_db(principal) as s:
        page = walkdowns.list(s, machine_id=machine_id, cursor=cursor, limit=limit)
        return WalkdownPage(items=[walkdown_out(w) for w in page.items], next_cursor=page.next_cursor)


@router.get("/walkdowns/{walkdown_id}", response_model=WalkdownOut)
def get_walkdown(walkdown_id: UUID, principal=Depends(require("plant:read"))) -> WalkdownOut:
    from store import walkdowns

    with tenant_db(principal) as s:
        return walkdown_out(walkdowns.get(s, walkdown_id))


@router.post("/walkdowns/{walkdown_id}/observations", response_model=RecordOut)
def record_observations(walkdown_id: UUID, body: ObservationBatch,
                        principal=Depends(require("plant:write"))) -> RecordOut:
    """Record a batch. Safe to retry: ids already stored are returned in `duplicates`."""
    from store import walkdowns

    batch = [walkdowns.ObservationIn(**o.model_dump()) for o in body.observations]
    with tenant_db(principal) as s:
        r = walkdowns.record(s, walkdown_id, batch)
        return RecordOut(accepted=[str(x) for x in r.accepted], duplicates=[str(x) for x in r.duplicates])


@router.get("/walkdowns/{walkdown_id}/observations", response_model=ObservationPage)
def list_observations(
    walkdown_id: UUID,
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("plant:read")),
) -> ObservationPage:
    from store import walkdowns

    with tenant_db(principal) as s:
        page = walkdowns.list_observations(s, walkdown_id, cursor=cursor, limit=limit)
        return ObservationPage(items=[observation_out(o) for o in page.items], next_cursor=page.next_cursor)


@router.post("/walkdowns/{walkdown_id}/finish", response_model=WalkdownOut)
def finish_walkdown(walkdown_id: UUID, principal=Depends(require("plant:write"))) -> WalkdownOut:
    from store import walkdowns

    with tenant_db(principal) as s:
        return walkdown_out(walkdowns.finish(s, walkdown_id))


@router.get("/devices/{device_id}/observations", response_model=ObservationPage)
def device_observations(device_id: UUID, limit: int = Query(20, ge=1, le=100),
                        principal=Depends(require("plant:read"))) -> ObservationPage:
    """Newest walkdown observations of one device ("Seen in walkdown" on the device page)."""
    from store import walkdowns

    with tenant_db(principal) as s:
        return ObservationPage(items=[observation_out(o) for o in walkdowns.latest_for_device(s, device_id, limit)])
