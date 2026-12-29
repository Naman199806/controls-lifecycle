"""Stored history of one line for the map's shift replay and overlays (brief 313). Read only, bounded, tenant scoped (RLS).

Stops come from ``downtime_event`` (live collectors and MES imports). "Seen" says when a machine has a record at all: its
tag readings where it has any in the window, else the production runs of the machine or its line. Buffer levels are the
minute rollups of parameters named like a buffer (brief 293).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence
from uuid import UUID

from . import live
from ._sql import one_or_none, rows
from .session import TenantSession
from .timeseries.reads import RAW_TAIL, buckets
from .timeseries.rollups import floor_minute, rolled_through

SEEN_BIN = timedelta(minutes=10)
MAX_STOPS = 5000
MAX_BUFFERS = 200


@dataclass(frozen=True)
class Stop:
    machine_id: UUID
    state: str                  # stopped | faulted
    started_at: datetime
    ended_at: Optional[datetime]
    reason_code: Optional[str]
    reason_text: Optional[str]
    planned: bool


@dataclass(frozen=True)
class Buffer:
    machine_id: UUID
    name: str
    unit: Optional[str]
    points: list[tuple[datetime, float]]


def latest_record(s: TenantSession, line_id: UUID, machine_ids: Sequence[UUID]) -> Optional[datetime]:
    """The newest moment anything is stored about this line, so replay opens on the last shift that has history."""
    r = one_or_none(s, """
        select greatest(
          (select max(greatest(started_at, ended_at)) from downtime_event
            where line_id = :l or machine_id = any(cast(:ids as uuid[]))),
          (select max(ended_at) from production_run where line_id = :l or machine_id = any(cast(:ids as uuid[]))),
          (select max(last_ts) from process_parameter where machine_id = any(cast(:ids as uuid[])))) as at""",
                    l=line_id, ids=[str(m) for m in machine_ids])
    return r.at if r else None


def stops(s: TenantSession, machine_ids: Sequence[UUID], start: datetime, end: datetime) -> list[Stop]:
    """Stops of these machines overlapping [start, end); a live stop still open has ``ended_at`` None."""
    if not machine_ids:
        return []
    return [Stop(r.machine_id, r.state, r.started_at, r.ended_at, r.reason_code, r.reason_text, r.planned)
            for r in rows(s, """
        select machine_id, coalesce(live_state, 'stopped') as state, started_at,
               case when is_open then null else ended_at end as ended_at, reason_code, reason_text, planned
        from downtime_counted
        where machine_id = any(cast(:ids as uuid[])) and started_at < :b and (is_open or ended_at > :a)
        order by started_at limit :n""", ids=[str(m) for m in machine_ids], a=start, b=end, n=MAX_STOPS)]


def unassigned_stops(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> int:
    """Stops on the line that name no machine: the map cannot place them, so it says how many."""
    return one_or_none(s, """
        select count(*) as n from downtime_counted
        where line_id = :l and machine_id is null and started_at < :b and ended_at > :a""",
                       l=line_id, a=start, b=end).n


def _merge(spans: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[tuple[datetime, datetime]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def seen(s: TenantSession, line_id: UUID, machine_ids: Sequence[UUID], start: datetime,
         end: datetime, *, now: Optional[datetime] = None) -> dict[UUID, list[tuple[datetime, datetime]]]:
    """When each machine has a record in [start, end). Readings count in 10-minute steps."""
    if not machine_ids:
        return {}
    ids = [str(m) for m in machine_ids]
    # Minute rollups up to where the worker got, raw readings after it: the same split as store.timeseries.reads.
    done = rolled_through(s)
    t_now = now or datetime.now(timezone.utc)
    cut = min(floor_minute(t_now - RAW_TAIL), done) if done is not None else start
    cut = min(max(cut, start), end)
    got = rows(s, """
        select p.machine_id, floor(extract(epoch from (x.ts - cast(:a as timestamptz))) / :bin)::int as slot
        from process_parameter p join (
            select parameter_id, bucket as ts from ts_minute
             where parameter_id = any(select id from process_parameter where machine_id = any(cast(:ids as uuid[])))
               and bucket >= :a and bucket < :cut
            union all
            select parameter_id, ts from tag_reading
             where parameter_id = any(select id from process_parameter where machine_id = any(cast(:ids as uuid[])))
               and ts >= :cut and ts < :b
        ) x on x.parameter_id = p.id
        group by 1, 2""", ids=ids, a=start, b=end, cut=cut, bin=SEEN_BIN.total_seconds())
    spans: dict[UUID, list[tuple[datetime, datetime]]] = {}
    for r in got:
        a = start + SEEN_BIN * r.slot
        spans.setdefault(r.machine_id, []).append((a, min(a + SEEN_BIN, end)))

    without = [m for m in machine_ids if m not in spans]
    if without:
        runs = rows(s, """
            select machine_id, started_at, ended_at from production_counted
            where (line_id = :l or machine_id = any(cast(:ids as uuid[]))) and started_at < :b and ended_at > :a
            limit 5000""", l=line_id, ids=ids, a=start, b=end)
        for m in without:
            spans[m] = [(max(r.started_at, start), min(r.ended_at, end)) for r in runs
                        if r.machine_id is None or r.machine_id == m]
    return {m: _merge(v) for m, v in spans.items()}


def buffers(s: TenantSession, machine_ids: Sequence[UUID], start: datetime, end: datetime) -> list[Buffer]:
    """Minute averages of the parameters named like a buffer or accumulation level."""
    if not machine_ids:
        return []
    params = rows(s, """
        select id, machine_id, name, unit from process_parameter
        where machine_id = any(cast(:ids as uuid[])) and name ~* 'buffer|accumulat' order by id limit :n""",
                  ids=[str(m) for m in machine_ids], n=MAX_BUFFERS)
    if not params:
        return []
    by_param: dict[UUID, list[tuple[datetime, float]]] = {}
    for b in buckets(s, [p.id for p in params], start, end, step="minute"):
        by_param.setdefault(b.parameter_id, []).append((b.ts, round(float(b.avg), 3)))
    return [Buffer(p.machine_id, p.name, p.unit, by_param[p.id]) for p in params if p.id in by_param]


__all__ = ["Buffer", "Stop", "buffers", "latest_record", "live", "seen", "stops", "unassigned_stops"]
