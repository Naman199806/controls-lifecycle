"""Reads that serve KPIs and charts from rollups; raw readings only for the last hour (brief 293).

A request for [start, end) is answered from three sources that never overlap:

* ``ts_hour`` for whole hours before ``cut_hour`` (only when the caller wants hourly or daily buckets),
* ``ts_minute`` from there up to ``cut``,
* raw ``process_sample`` rows from ``cut`` on, bucketed by minute.

``cut`` is one hour before ``now``, but never later than the tenant's ``rolled_through``: if the worker is behind, more of
the answer comes from raw (slower, still correct). Buckets are UTC; callers that want plant-local days pass the window
they mean (a shift is a ``start``/``end`` pair) and use ``summary``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence
from uuid import UUID

from .._sql import rows
from ..errors import StoreInvalidInput
from ..session import TenantSession
from .rollups import floor_hour, floor_minute, rolled_through

STEPS = ("minute", "hour", "day")
RAW_TAIL = timedelta(hours=1)
MAX_PARAMETERS = 2_000
MAX_SPAN_MINUTE = timedelta(days=2)
MAX_SPAN = timedelta(days=800)


@dataclass(frozen=True)
class Bucket:
    parameter_id: UUID
    ts: datetime
    n: int
    avg: float
    min: float
    max: float
    stddev: Optional[float]


@dataclass(frozen=True)
class ParameterSummary:
    parameter_id: UUID
    name: str
    unit: Optional[str]
    n: int
    avg: float
    min: float
    max: float
    stddev: Optional[float]


_SOURCES = """
  select parameter_id, bucket, n, sum_v, sum_sq, min_v, max_v from ts_hour
   where parameter_id = any(cast(:ids as uuid[])) and bucket >= :start_h and bucket < :cut_h
  union all
  select parameter_id, bucket, n, sum_v, sum_sq, min_v, max_v from ts_minute
   where parameter_id = any(cast(:ids as uuid[])) and bucket >= :min_from and bucket < :cut
  union all
  select parameter_id, date_trunc('minute', ts, 'UTC'), count(*), sum(value), sum(value * value), min(value), max(value)
   from process_sample
   where parameter_id = any(cast(:ids as uuid[])) and ts >= :cut and ts < :end
   group by parameter_id, date_trunc('minute', ts, 'UTC')"""


def _bad(field: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field})


def _plan(s: TenantSession, parameter_ids: Sequence[UUID], start: datetime, end: datetime, step: str,
          now: Optional[datetime]) -> dict:
    if step not in STEPS:
        raise _bad("step", f"step must be one of {list(STEPS)}")
    if len(parameter_ids) > MAX_PARAMETERS:
        raise _bad("parameters", f"at most {MAX_PARAMETERS} parameters per request")
    if start.tzinfo is None or end.tzinfo is None:
        raise _bad("start", "start and end must be timezone-aware")
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    if step != "minute":
        start = floor_hour(start)
    if end <= start:
        raise _bad("end", "end must be after start")
    if end - start > MAX_SPAN:
        raise _bad("end", f"at most {MAX_SPAN.days} days per request")
    if step == "minute" and end - start > MAX_SPAN_MINUTE:
        raise _bad("step", "minute buckets are for up to 2 days; ask for hours or days")
    t_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    done = rolled_through(s)
    cut = floor_minute(t_now - RAW_TAIL)
    cut = min(cut, done) if done is not None else start
    cut = min(max(cut, start), end)
    start_h = floor_hour(start) if step != "minute" else start
    cut_h = max(floor_hour(cut), start_h) if step != "minute" else start       # no hour part for minute buckets
    min_from = cut_h if step != "minute" else floor_minute(start)
    return {"ids": list(parameter_ids), "start_h": start_h, "cut_h": cut_h, "min_from": min_from, "cut": cut,
            "end": end}


def _std(n: int, sum_v: float, sum_sq: float) -> Optional[float]:
    if n < 2:
        return None
    return math.sqrt(max(0.0, (sum_sq - sum_v * sum_v / n) / (n - 1)))


def buckets(s: TenantSession, parameter_ids: Sequence[UUID], start: datetime, end: datetime, *, step: str = "hour",
            now: Optional[datetime] = None) -> list[Bucket]:
    """Aggregates per parameter and bucket for [start, end). Hour and day buckets start on the UTC hour / day boundary
    at or before ``start``."""
    if not parameter_ids:
        return []
    p = _plan(s, parameter_ids, start, end, step, now)
    got = rows(s, f"""
        select parameter_id, date_trunc('{step}', bucket, 'UTC') as b, sum(n)::bigint as n, sum(sum_v) as sv,
               sum(sum_sq) as sq, min(min_v) as lo, max(max_v) as hi
        from ({_SOURCES}) x group by parameter_id, date_trunc('{step}', bucket, 'UTC')
        order by parameter_id, b""", **p)
    return [Bucket(r.parameter_id, r.b, int(r.n), r.sv / r.n, r.lo, r.hi, _std(int(r.n), r.sv, r.sq)) for r in got]


def summary(s: TenantSession, parameter_ids: Sequence[UUID], start: datetime, end: datetime, *,
            now: Optional[datetime] = None) -> list[ParameterSummary]:
    """One row per parameter over exactly [start, end) to the minute (a shift, a day, a week)."""
    if not parameter_ids:
        return []
    span = end - start
    step = "minute" if span <= MAX_SPAN_MINUTE else "hour"
    # whole windows longer than two days are answered from hours: align them to the hour so no edge is half counted
    if step == "hour":
        start, end = floor_hour(start), floor_hour(end) + (timedelta(hours=1) if end != floor_hour(end) else timedelta(0))
    p = _plan(s, parameter_ids, start, end, step, now)
    got = rows(s, f"""
        select x.parameter_id, pp.name, pp.unit, sum(x.n)::bigint as n, sum(x.sum_v) as sv, sum(x.sum_sq) as sq,
               min(x.min_v) as lo, max(x.max_v) as hi
        from ({_SOURCES}) x join process_parameter pp on pp.id = x.parameter_id
        group by x.parameter_id, pp.name, pp.unit order by pp.name""", **p)
    return [ParameterSummary(r.parameter_id, r.name, r.unit, int(r.n), r.sv / r.n, r.lo, r.hi,
                             _std(int(r.n), r.sv, r.sq)) for r in got]


def parameter_ids_of(s: TenantSession, machine_ids: Sequence[UUID]) -> list[UUID]:
    if not machine_ids:
        return []
    return [r.id for r in rows(s, "select id from process_parameter where machine_id = any(cast(:m as uuid[])) "
                                  "order by id", m=list(machine_ids))]


def shift_stats(s: TenantSession, machine_ids: Sequence[UUID], shift_start: datetime, shift_end: datetime, *,
                now: Optional[datetime] = None) -> list[ParameterSummary]:
    """Min, average, max and count of every tag of these machines over a shift."""
    return summary(s, parameter_ids_of(s, machine_ids), shift_start, shift_end, now=now)


def trend(s: TenantSession, parameter_ids: Sequence[UUID], *, days: int = 30, step: str = "hour",
          now: Optional[datetime] = None) -> list[Bucket]:
    """The last ``days`` days of hourly (or daily) buckets: the 30-day trend chart."""
    if not 1 <= days <= 400:
        raise _bad("days", "days must be 1 to 400")
    t_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return buckets(s, parameter_ids, t_now - timedelta(days=days), t_now, step=step, now=t_now)


def weekly_summary(s: TenantSession, machine_ids: Sequence[UUID], week_start: datetime, *,
                   now: Optional[datetime] = None) -> list[Bucket]:
    """Per-day aggregates of every tag of these machines for the 7 days from ``week_start``: the weekly review."""
    return buckets(s, parameter_ids_of(s, machine_ids), week_start, week_start + timedelta(days=7), step="day", now=now)
