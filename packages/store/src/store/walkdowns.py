"""Walkdown repository: what a person saw in a machine's cabinets, stored apart from PLC data.

Observations never update ``device``. Each carries provenance (observed_by, observed_at,
walkdown_id). Observation ids come from the client, so an offline queue can retry a batch
and get the same answer without duplicates. Nothing here decides compatibility.
"""
from __future__ import annotations

import os
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from parser import normalize_catalog_number

from ._sql import one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession

# Must match the CHECK constraints in db/migrations/0012_walkdowns.sql (a test keeps them in sync).
KINDS = frozenset({"confirm", "wrong_part", "missing", "add_device", "spares", "note", "nameplate"})
ORIGINS = frozenset({"person", "nameplate_ai"})
NEEDS_DEVICE = KINDS - {"add_device", "note"}
NEEDS_CATALOG = frozenset({"wrong_part", "add_device", "nameplate"})
MAX_BATCH = 200
MAX_CATALOG = 120
MAX_TEXT = 200
MAX_NOTE = 2000
MAX_SPARES = 100_000


def uuid7() -> UUID:
    """UUIDv7 (time-sortable). Python 3.12 has no uuid.uuid7."""
    ms = time.time_ns() // 1_000_000
    rand = int.from_bytes(os.urandom(10), "big")
    value = (ms & ((1 << 48) - 1)) << 80 | rand
    value = (value & ~(0xF << 76)) | (0x7 << 76)        # version 7
    value = (value & ~(0x3 << 62)) | (0x2 << 62)        # RFC 4122 variant
    return UUID(int=value)


@dataclass(frozen=True)
class Walkdown:
    id: UUID
    machine_id: UUID
    status: str
    started_by: UUID | None
    started_at: datetime
    finished_at: datetime | None
    observation_count: int = 0


@dataclass(frozen=True)
class ObservationIn:
    id: UUID
    kind: str
    observed_at: datetime
    device_id: UUID | None = None
    seen_catalog_number: str | None = None
    device_name: str | None = None
    cabinet: str | None = None
    spares_on_shelf: int | None = None
    note: str | None = None
    origin: str = "person"
    confidence: float | None = None


@dataclass(frozen=True)
class Observation:
    id: UUID
    walkdown_id: UUID
    kind: str
    origin: str
    device_id: UUID | None
    seen_catalog_number: str | None
    seen_catalog_base: str | None
    seen_series: str | None
    device_name: str | None
    cabinet: str | None
    spares_on_shelf: int | None
    note: str | None
    confidence: float | None
    observed_by: UUID | None
    observed_at: datetime
    recorded_at: datetime


@dataclass(frozen=True)
class RecordResult:
    accepted: list[UUID] = field(default_factory=list)
    duplicates: list[UUID] = field(default_factory=list)


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def _text(value: str | None, name: str, limit: int) -> None:
    if value is not None and not (0 < len(value.strip()) and len(value) <= limit):
        raise _bad(name, f"{name} must be 1-{limit} characters")


def validate(o: ObservationIn) -> None:
    """Raise StoreInvalidInput (details.field names the problem) before any SQL runs."""
    if o.kind not in KINDS:
        raise StoreInvalidInput(f"unknown observation kind {o.kind!r}",
                                details={"field": "kind", "allowed": sorted(KINDS)})
    if o.origin not in ORIGINS:
        raise StoreInvalidInput(f"unknown observation origin {o.origin!r}",
                                details={"field": "origin", "allowed": sorted(ORIGINS)})
    if o.kind in NEEDS_DEVICE and o.device_id is None:
        raise _bad("device_id", f"a {o.kind} observation needs device_id")
    _text(o.seen_catalog_number, "seen_catalog_number", MAX_CATALOG)
    if o.kind in NEEDS_CATALOG and o.seen_catalog_number is None:
        raise _bad("seen_catalog_number", f"a {o.kind} observation needs seen_catalog_number")
    _text(o.device_name, "device_name", MAX_TEXT)
    _text(o.cabinet, "cabinet", MAX_TEXT)
    if o.kind == "spares" and o.spares_on_shelf is None:
        raise _bad("spares_on_shelf", "a spares observation needs spares_on_shelf")
    if o.spares_on_shelf is not None and not 0 <= o.spares_on_shelf <= MAX_SPARES:
        raise _bad("spares_on_shelf", f"spares_on_shelf must be 0-{MAX_SPARES}")
    if o.note is not None and len(o.note) > MAX_NOTE:
        raise _bad("note", f"note must be at most {MAX_NOTE} characters")
    if o.kind == "note" and not (o.note and o.note.strip()):
        raise _bad("note", "a note observation needs note text")
    if o.confidence is not None and not 0 <= o.confidence <= 1:
        raise _bad("confidence", "confidence must be between 0 and 1")
    if o.observed_at.tzinfo is None:
        raise _bad("observed_at", "observed_at must include a timezone")


_W_COLS = ("w.id, w.machine_id, w.status, w.started_by, w.started_at, w.finished_at, "
           "(select count(*) from walkdown_observation x where x.walkdown_id = w.id) as n")
_W_SELECT = f"select {_W_COLS} from walkdown w"
_O_COLS = ("id, walkdown_id, kind, origin, device_id, seen_catalog_number, device_name, cabinet, "
           "spares_on_shelf, note, confidence, observed_by, observed_at, recorded_at")
_O_SELECT = f"select {_O_COLS} from walkdown_observation"


def _map_w(r) -> Walkdown:
    return Walkdown(id=r.id, machine_id=r.machine_id, status=r.status, started_by=r.started_by,
                    started_at=r.started_at, finished_at=r.finished_at, observation_count=int(r.n))


def _map_o(r) -> Observation:
    base = series = None
    if r.seen_catalog_number:
        base, series = normalize_catalog_number(r.seen_catalog_number)
    return Observation(
        id=r.id, walkdown_id=r.walkdown_id, kind=r.kind, origin=r.origin, device_id=r.device_id,
        seen_catalog_number=r.seen_catalog_number, seen_catalog_base=base or None, seen_series=series,
        device_name=r.device_name, cabinet=r.cabinet, spares_on_shelf=r.spares_on_shelf, note=r.note,
        confidence=None if r.confidence is None else float(r.confidence), observed_by=r.observed_by,
        observed_at=r.observed_at, recorded_at=r.recorded_at,
    )


def get(s: TenantSession, walkdown_id: UUID) -> Walkdown:
    r = one_or_none(s, f"{_W_SELECT} where w.id = :id", id=walkdown_id)
    if r is None:
        raise StoreNotFound(f"walkdown {walkdown_id} not found",
                            details={"table": "walkdown", "id": str(walkdown_id)})
    return _map_w(r)


def start(s: TenantSession, machine_id: UUID, *, walkdown_id: UUID | None = None) -> Walkdown:
    """Open a walkdown on a machine. Retrying with the same ``walkdown_id`` returns the same row."""
    require_visible(s, "machine", machine_id)
    wid = walkdown_id or uuid7()
    one_or_none(s, "insert into walkdown (id, tenant_id, machine_id, started_by) values (:id, :t, :m, :u) "
                   "on conflict (id) do nothing returning id",
                id=wid, t=s.tenant_id, m=machine_id, u=s.user_id)
    w = get(s, wid)
    if w.machine_id != machine_id:
        raise StoreInvalidInput("walkdown id already used for another machine",
                                details={"field": "id", "id": str(wid)})
    return w


def finish(s: TenantSession, walkdown_id: UUID) -> Walkdown:
    """Close a walkdown. Finishing twice keeps the first finished_at."""
    get(s, walkdown_id)
    one_or_none(s, "update walkdown set status = 'finished', finished_at = now() "
                   "where id = :id and status = 'open' returning id", id=walkdown_id)
    return get(s, walkdown_id)


def list(s: TenantSession, machine_id: UUID | None = None,  # noqa: A001
         cursor: str | None = None, limit: int | None = None) -> Page[Walkdown]:
    where, params = [], {}
    if machine_id is not None:
        where.append("w.machine_id = :m")
        params["m"] = machine_id
    # paged_by_id appends "id > :_after" and "order by id": unambiguous because only w has an
    # outer-level id column (the count is a scalar subquery).
    return paged_by_id(s, "walkdown", _W_SELECT, where, params, cursor, limit, _map_w)


def record(s: TenantSession, walkdown_id: UUID, observations: Iterable[ObservationIn]) -> RecordResult:
    """Store a batch. Ids already stored come back as ``duplicates``; nothing is written twice."""
    batch: dict[UUID, ObservationIn] = {}
    for o in observations:
        validate(o)
        batch.setdefault(o.id, o)
    if len(batch) > MAX_BATCH:
        raise StoreInvalidInput(f"at most {MAX_BATCH} observations per request",
                                details={"field": "observations", "limit": MAX_BATCH})
    w = get(s, walkdown_id)
    if not batch:
        return RecordResult()
    ids = [*batch]
    seen = {r.id for r in rows(s, "select id from walkdown_observation where id = any(:ids)", ids=ids)}
    new = [o for o in batch.values() if o.id not in seen]
    if new and w.status != "open":
        raise StoreInvalidTransition("walkdown is finished; start a new one to record more",
                                     details={"walkdown_id": str(walkdown_id), "status": w.status})
    dev_ids = {o.device_id for o in new if o.device_id is not None}
    if dev_ids:
        ok = {r.id for r in rows(s, "select id from device where id = any(:ids) and machine_id = :m",
                                 ids=[*dev_ids], m=w.machine_id)}
        if dev_ids - ok:
            raise StoreInvalidInput("device is not on this walkdown's machine",
                                    details={"field": "device_id",
                                             "ids": sorted(str(x) for x in dev_ids - ok)})
    accepted: list[UUID] = []
    for o in new:
        r = one_or_none(
            s,
            "insert into walkdown_observation (id, tenant_id, walkdown_id, device_id, kind, origin,"
            " seen_catalog_number, device_name, cabinet, spares_on_shelf, note, confidence,"
            " observed_by, observed_at)"
            " values (:id, :t, :w, :d, :k, :src, :cat, :name, :cab, :sp, :note, :conf, :u, :at)"
            " on conflict (id) do nothing returning id",
            id=o.id, t=s.tenant_id, w=walkdown_id, d=o.device_id, k=o.kind, src=o.origin,
            cat=o.seen_catalog_number.strip() if o.seen_catalog_number else None,
            name=o.device_name, cab=o.cabinet, sp=o.spares_on_shelf, note=o.note,
            conf=o.confidence, u=s.user_id, at=o.observed_at,
        )
        if r is not None:
            accepted.append(o.id)
    return RecordResult(accepted=accepted, duplicates=[i for i in ids if i not in set(accepted)])


def list_observations(s: TenantSession, walkdown_id: UUID, cursor: str | None = None,
                      limit: int | None = None) -> Page[Observation]:
    require_visible(s, "walkdown", walkdown_id)
    return paged_by_id(s, "walkdown_observation", _O_SELECT, ["walkdown_id = :w"], {"w": walkdown_id},
                       cursor, limit, _map_o)


def latest_for_device(s: TenantSession, device_id: UUID, limit: int = 20) -> list[Observation]:
    """Newest observations of one device, across walkdowns (for "Seen in walkdown")."""
    n = max(1, min(int(limit), 100))
    return [_map_o(r) for r in rows(
        s, f"{_O_SELECT} where device_id = :d order by observed_at desc, id desc limit :n", d=device_id, n=n)]
