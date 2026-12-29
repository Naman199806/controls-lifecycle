"""Live data from on-prem collectors (OPC UA, brief 85; MQTT, brief 86): samples and machine states.

* ``save_samples``: values read from a tag land in ``tag_reading`` (the parameter is created by tag name
  on first sight, through the same helper a historian import uses). One value per parameter and timestamp:
  a resent value is counted as a duplicate and never overwrites the stored one.
* ``save_events``: machine state changes. ``stopped`` / ``faulted`` open a ``downtime_event`` (ended_at =
  started_at while open, ``is_open``); the next ``running`` or ``idle`` closes it at its timestamp; a
  stop of a different kind closes the open one and opens a new one. A state at or before the newest state
  already stored is ignored, so a collector resend is harmless.
* ``live_source``: one row per machine and collector kind with the tags seen, ``last_seen`` (upload time)
  and the newest state.

Samples feed brief 77's SPC on its next evaluation; closed stops feed brief 75's KPIs. Read-only toward
plant systems: these are copies of values read from a server or broker, never written back. Every query
runs under the caller's tenant (RLS).
"""
from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .catch_up import NOT_KNOWN_SQL, not_known  # noqa: F401 - read beside machine_states
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .process_params import MAX_SAMPLES_PER_PARAMETER, _apply_retention, _ensure_parameters, _refresh_counts  # noqa: F401
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("opcua", "mqtt")
STATES = ("running", "stopped", "faulted", "idle")
STOP_STATES = frozenset({"stopped", "faulted"})
MAX_SAMPLES_PER_CALL = 5_000
MAX_EVENTS_PER_CALL = 5_000
MAX_TAGS_PER_SOURCE = 500
MAX_TAG = 200
MAX_UNIT = 40
MAX_REASON_CODE = 100
MAX_REASON_TEXT = 500


@dataclass(frozen=True)
class SampleIn:
    tag: str
    ts: datetime
    value: float
    unit: Optional[str] = None


@dataclass(frozen=True)
class StateEventIn:
    state: str                        # running | stopped | faulted | idle
    ts: datetime
    reason_code: Optional[str] = None
    reason_text: Optional[str] = None


@dataclass(frozen=True)
class LiveSource:
    id: UUID
    kind: str
    machine_id: UUID
    tag_map: dict[str, Optional[str]]
    last_seen: Optional[datetime]
    sample_count: int
    event_count: int
    state: Optional[str]
    state_since: Optional[datetime]
    state_reason_code: Optional[str]
    state_reason_text: Optional[str]
    created_at: datetime


@dataclass(frozen=True)
class SamplesResult:
    source_id: UUID
    received: int
    accepted: int
    duplicates: int
    parameters: dict[str, UUID]
    last_seen: Optional[datetime]


@dataclass(frozen=True)
class EventsResult:
    source_id: UUID
    received: int
    opened: int
    closed: int
    ignored: int
    state: Optional[str]
    last_seen: Optional[datetime]


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise _bad("source", f"source must be one of {list(KINDS)}")


def _check_ts(ts: Any) -> None:
    if not isinstance(ts, datetime) or ts.tzinfo is None or ts.utcoffset() is None:
        raise _bad("ts", "timestamps must be timezone-aware (ISO 8601 with Z or an offset)")


def _opt_text(v: Optional[str], limit: int, name: str) -> Optional[str]:
    v = None if v is None else str(v).strip()
    if v and len(v) > limit:
        raise _bad(name, f"{name} must be at most {limit} characters")
    return v or None


# ---- sources -----------------------------------------------------------------------------------

_COLS = ("id, kind, machine_id, tag_map, last_seen, sample_count, event_count, state, state_since, "
         "state_reason_code, state_reason_text, created_at")


def _source(r: Any) -> LiveSource:
    tm = r.tag_map if isinstance(r.tag_map, dict) else json.loads(r.tag_map or "{}")
    return LiveSource(id=r.id, kind=r.kind, machine_id=r.machine_id, tag_map=tm, last_seen=r.last_seen,
                      sample_count=int(r.sample_count), event_count=int(r.event_count), state=r.state,
                      state_since=r.state_since, state_reason_code=r.state_reason_code,
                      state_reason_text=r.state_reason_text, created_at=r.created_at)


def _lock_source(s: TenantSession, kind: str, machine_id: UUID) -> LiveSource:
    """Get or create the (machine, kind) source and lock it: uploads for one machine apply one at a time."""
    _check_kind(kind)
    require_visible(s, "machine", machine_id)
    execute(s, "insert into live_source (id, tenant_id, kind, machine_id) values (:i, :t, :k, :m) "
               "on conflict (tenant_id, machine_id, kind) do nothing",
            i=uuid7(), t=s.tenant_id, k=kind, m=machine_id)
    r = one_or_none(s, f"select {_COLS} from live_source where machine_id = :m and kind = :k for update",
                    m=machine_id, k=kind)
    return _source(r)


def ensure_source(s: TenantSession, kind: str, machine_id: UUID) -> LiveSource:
    """The live source of a machine for one collector kind (created on first use)."""
    return _lock_source(s, kind, machine_id)


def get_source(s: TenantSession, source_id: UUID) -> LiveSource:
    r = one_or_none(s, f"select {_COLS} from live_source where id = :i", i=source_id)
    if r is None:
        raise StoreNotFound(f"live source {source_id} not found",
                            details={"table": "live_source", "id": str(source_id)})
    return _source(r)


def list_sources(s: TenantSession, *, machine_id: UUID | None = None, cursor: str | None = None,
                 limit: int | None = None) -> Page[LiveSource]:
    """Live sources of the tenant (optionally one machine), in id order (keyset on id)."""
    n = clamp_limit(limit)
    key = decode_cursor("live_source", cursor)
    where, params = ["kind = any (:kinds)"], {"lim": n + 1, "kinds": list(KINDS)}   # not connections' states
    if machine_id is not None:
        where.append("machine_id = :m")
        params["m"] = machine_id
    if key is not None:
        where.append("id > :after")
        params["after"] = UUID(key[0])
    got = rows(s, f"select {_COLS} from live_source where {' and '.join(where)} order by id limit :lim", **params)
    nxt = encode_cursor("live_source", [got[n - 1].id]) if len(got) > n else None
    return Page(items=[_source(r) for r in got[:n]], next_cursor=nxt)


# ---- samples -----------------------------------------------------------------------------------

def _clean_samples(samples: Sequence[SampleIn]) -> list[SampleIn]:
    if len(samples) > MAX_SAMPLES_PER_CALL:
        raise _bad("samples", f"at most {MAX_SAMPLES_PER_CALL} samples per call")
    out = []
    for x in samples:
        tag = (x.tag or "").strip()
        if not tag or len(tag) > MAX_TAG:
            raise _bad("tag", f"tags must be 1 to {MAX_TAG} characters")
        if isinstance(x.value, bool) or not isinstance(x.value, (int, float)) or not math.isfinite(x.value):
            raise _bad("value", "values must be finite numbers")
        _check_ts(x.ts)
        unit = _opt_text(x.unit, MAX_UNIT, "unit")
        out.append(SampleIn(tag=tag, ts=x.ts, value=float(x.value), unit=unit))
    return out


def save_samples(s: TenantSession, kind: str, machine_id: UUID, samples: Sequence[SampleIn], *,
                 max_samples: Optional[int] = None) -> SamplesResult:
    """Store one upload of live samples for a machine. Dedupe on (parameter, ts): first value wins.

    Retention is by time (store.timeseries: raw 30 days by default), not by count; ``max_samples`` is an optional
    per-parameter cap for callers that want one. The parameter's counts are updated from this upload, never by
    counting the table (it holds a month of one-second readings)."""
    _check_kind(kind)
    clean = _clean_samples(samples)
    src = _lock_source(s, kind, machine_id)

    first: dict[tuple[str, datetime], SampleIn] = {}
    for x in clean:
        first.setdefault((x.tag, x.ts), x)
    units: dict[str, Optional[str]] = {}
    for x in first.values():
        if units.get(x.tag) is None:
            units[x.tag] = x.unit
    ids = _ensure_parameters(s, machine_id, list(units.items())) if units else {}

    accepted = 0
    if first:
        from .timeseries.partitions import ensure_partitions     # lazy: timeseries.backfill imports this module

        ensure_partitions(s, min(x.ts for x in first.values()), max(x.ts for x in first.values()))
    for tag, pid in ids.items():
        batch = sorted((x for x in first.values() if x.tag == tag), key=lambda x: x.ts)
        n = execute(s, """
            insert into tag_reading (tenant_id, parameter_id, ts, value, source, live_source_id)
            select :t, :p, u.ts, u.v, :k, :src
            from unnest(cast(:ts as timestamptz[]), cast(:vs as double precision[])) as u(ts, v)
            on conflict (parameter_id, ts) do nothing""",
                            t=s.tenant_id, p=pid, k=kind, src=src.id, ts=[x.ts for x in batch],
                            vs=[x.value for x in batch])
        accepted += n
        if max_samples is not None:
            _apply_retention(s, pid, max_samples)
            _refresh_counts(s, pid)
        elif n:
            execute(s, """
                update process_parameter set sample_count = sample_count + :n,
                  first_ts = least(coalesce(first_ts, :a), :a),
                  last_value = (select value from tag_reading where parameter_id = :p order by ts desc limit 1),
                  last_ts = greatest(coalesce(last_ts, :b), :b), updated_at = now()
                where id = :p""", n=n, a=batch[0].ts, b=batch[-1].ts, p=pid)

    tag_map = dict(src.tag_map)
    for tag, unit in units.items():
        if tag in tag_map:
            if unit and not tag_map[tag]:
                tag_map[tag] = unit
        elif len(tag_map) < MAX_TAGS_PER_SOURCE:
            tag_map[tag] = unit
    r = one_or_none(s, """
        update live_source set tag_map = cast(:tm as jsonb), sample_count = sample_count + :n,
          last_seen = now(), updated_at = now()
        where id = :i returning last_seen""", tm=json.dumps(tag_map), n=accepted, i=src.id)
    return SamplesResult(source_id=src.id, received=len(clean), accepted=accepted,
                         duplicates=len(clean) - accepted, parameters=ids, last_seen=r.last_seen)


# ---- machine states ----------------------------------------------------------------------------

def _clean_events(events: Sequence[StateEventIn]) -> list[StateEventIn]:
    if len(events) > MAX_EVENTS_PER_CALL:
        raise _bad("events", f"at most {MAX_EVENTS_PER_CALL} events per call")
    out = []
    for e in events:
        if e.state not in STATES:
            raise _bad("state", f"state must be one of {list(STATES)}")
        _check_ts(e.ts)
        out.append(StateEventIn(state=e.state, ts=e.ts,
                                reason_code=_opt_text(e.reason_code, MAX_REASON_CODE, "reason_code"),
                                reason_text=_opt_text(e.reason_text, MAX_REASON_TEXT, "reason_text")))
    return sorted(out, key=lambda e: e.ts)       # stable: same-ts events keep their order


def save_events(s: TenantSession, kind: str, machine_id: UUID, events: Sequence[StateEventIn]) -> EventsResult:
    """Apply machine state changes in time order (see the module docstring for the rules)."""
    _check_kind(kind)
    clean = _clean_events(events)
    src = _lock_source(s, kind, machine_id)
    line_id = one_or_none(s, "select line_id from machine where id = :m", m=machine_id).line_id
    open_ev = one_or_none(s, "select id, started_at from downtime_event "
                             "where machine_id = :m and source = :k and is_open for update", m=machine_id, k=kind)
    state, since = src.state, src.state_since
    code, text_ = src.state_reason_code, src.state_reason_text
    opened = closed = ignored = 0

    for e in clean:
        if since is not None and (e.ts < since or (e.ts == since and e.state == state)):
            ignored += 1                         # stale or resent
            continue
        if e.state == state and not (e.state in STOP_STATES and e.reason_code and e.reason_code != code):
            ignored += 1                         # no change
            continue
        if open_ev is not None:
            execute(s, "update downtime_event set ended_at = greatest(started_at, :b), is_open = false "
                       "where id = :i", b=e.ts, i=open_ev.id)
            closed += 1
            open_ev = None
        if e.state in STOP_STATES:
            ev_id = uuid7()
            n = execute(s, """
                insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at,
                                            reason_code, reason_text, planned, match_method, source, live_source_id,
                                            live_state, is_open)
                values (:i, :t, :l, :m, :key, :a, :a, :code, :text, false, :method, :k, :src, :st, true)
                on conflict (tenant_id, natural_key) do nothing""",
                        i=ev_id, t=s.tenant_id, l=line_id, m=machine_id,
                        key=f"live:{kind}:{machine_id}:{e.ts.isoformat()}", a=e.ts, code=e.reason_code,
                        text=e.reason_text or e.state, method=f"live:{kind}", k=kind, src=src.id, st=e.state)
            if n:
                opened += 1
                open_ev = one_or_none(s, "select id, started_at from downtime_event where id = :i", i=ev_id)
        state, since, code, text_ = e.state, e.ts, e.reason_code, e.reason_text

    r = one_or_none(s, """
        update live_source set state = :st, state_since = :since, state_reason_code = :code,
          state_reason_text = :text, event_count = event_count + :n, last_seen = now(), updated_at = now()
        where id = :i returning last_seen""",
                    st=state, since=since, code=code, text=text_, n=len(clean) - ignored, i=src.id)
    return EventsResult(source_id=src.id, received=len(clean), opened=opened, closed=closed, ignored=ignored,
                        state=state, last_seen=r.last_seen)


__all__ = [
    "KINDS", "MAX_EVENTS_PER_CALL", "MAX_SAMPLES_PER_CALL", "MAX_TAGS_PER_SOURCE", "STATES", "EventsResult",
    "LiveSource", "SampleIn", "SamplesResult", "StateEventIn", "ensure_source", "get_source", "list_sources",
    "save_events", "save_samples",
]


# ---- read side for the live line view (brief 86) -------------------------------------------------------


@dataclass(frozen=True)
class LiveState:
    machine_id: UUID
    state: str
    since: Optional[datetime]
    reason_code: Optional[str]
    reason_text: Optional[str]
    source: Optional[str]
    last_seen: Optional[datetime]


@dataclass(frozen=True)
class LiveDowntime:
    machine_id: UUID
    state: str
    started_at: datetime
    ended_at: Optional[datetime]
    reason_code: Optional[str]
    reason_text: Optional[str]


def machine_states(s: TenantSession, machine_ids: Sequence[UUID]) -> dict[UUID, LiveState]:
    """Newest known state per machine across its collector sources (the source seen most recently wins)."""
    if not machine_ids:
        return {}
    got = rows(s, """
        select distinct on (machine_id) machine_id, kind, state, state_since, state_reason_code,
               state_reason_text, last_seen
        from live_source where machine_id = any(cast(:ids as uuid[])) and state is not null
          and not """ + NOT_KNOWN_SQL.format(machine="live_source.machine_id") + """
        order by machine_id, state_since desc nulls last, last_seen desc nulls last""",
               ids=[str(m) for m in machine_ids])
    return {r.machine_id: LiveState(machine_id=r.machine_id, state=r.state, since=r.state_since,
                                    reason_code=r.state_reason_code, reason_text=r.state_reason_text,
                                    source=r.kind, last_seen=r.last_seen) for r in got}


def downtime_between(s: TenantSession, machine_ids: Sequence[UUID], start: datetime,
                     end: datetime) -> list[LiveDowntime]:
    """Downtime overlapping [start, end] for these machines; an open live event has ended_at None."""
    if not machine_ids:
        return []
    got = rows(s, """
        select machine_id, coalesce(live_state, 'stopped') as state, started_at,
               case when is_open then null else ended_at end as ended_at, reason_code, reason_text
        from downtime_counted
        where machine_id = any(cast(:ids as uuid[])) and not planned and started_at <= :b and (is_open or ended_at >= :a)
        order by started_at limit 5000""", ids=[str(m) for m in machine_ids], a=start, b=end)
    return [LiveDowntime(machine_id=r.machine_id, state=r.state, started_at=r.started_at, ended_at=r.ended_at,
                         reason_code=r.reason_code, reason_text=r.reason_text) for r in got]
