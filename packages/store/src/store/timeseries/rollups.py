"""Per-minute and per-hour aggregates, kept up to date as data lands (brief 293).

``refresh_rollups`` is run by the worker every minute for each tenant. It recomputes the minute buckets from raw readings
since the last point the tenant was complete (minus a 10 minute overlap for late rows), then the hour buckets that those
minutes belong to. Recomputing a bucket from raw replaces it, so running the same window twice changes nothing.

``rolled_through`` is the promise reads rely on: every minute before it is in ``ts_minute`` and ``ts_hour``. If the worker
stops, reads fall back to raw for the part that is not rolled up yet, so numbers stay right and only get slower.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .._sql import execute, one_or_none, rows
from ..session import ServiceSession, TenantSession
from .partitions import ensure_minute_partitions
from .settings import get_retention

OVERLAP = timedelta(minutes=10)
CHUNK = timedelta(days=1)
MAX_CATCH_UP = timedelta(days=62)      # a refresh never reaches further back than this in one call


def floor_minute(ts: datetime) -> datetime:
    return ts.astimezone(timezone.utc).replace(second=0, microsecond=0)


def floor_hour(ts: datetime) -> datetime:
    return floor_minute(ts).replace(minute=0)


def _now(now: Optional[datetime]) -> datetime:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now


@dataclass(frozen=True)
class RefreshResult:
    rolled_through: datetime
    minute_rows: int
    hour_rows: int


def rolled_through(s: TenantSession) -> Optional[datetime]:
    r = one_or_none(s, "select rolled_through from ts_rollup_state where tenant_id = :t", t=s.tenant_id)
    return None if r is None else r.rolled_through


def _recompute(s: TenantSession, a: datetime, b: datetime) -> tuple[int, int]:
    """Replace the minute and hour buckets of [a, b) (a on an hour, b on a minute) from raw. Returns (minute, hour) rows."""
    ensure_minute_partitions(s, a, b)
    m = execute(s, """
        insert into ts_minute (tenant_id, parameter_id, bucket, n, sum_v, sum_sq, min_v, max_v)
        select :t, parameter_id, date_trunc('minute', ts, 'UTC'), count(*), sum(value), sum(value * value),
               min(value), max(value)
        from tag_reading where tenant_id = :t and ts >= :a and ts < :b
        group by parameter_id, date_trunc('minute', ts, 'UTC')
        on conflict (parameter_id, bucket) do update set tenant_id = excluded.tenant_id, n = excluded.n,
          sum_v = excluded.sum_v, sum_sq = excluded.sum_sq, min_v = excluded.min_v, max_v = excluded.max_v""",
                t=s.tenant_id, a=a, b=b)
    h = execute(s, """
        insert into ts_hour (tenant_id, parameter_id, bucket, n, sum_v, sum_sq, min_v, max_v)
        select :t, parameter_id, date_trunc('hour', bucket, 'UTC'), sum(n), sum(sum_v), sum(sum_sq), min(min_v), max(max_v)
        from ts_minute where tenant_id = :t and bucket >= :a and bucket < :b
        group by parameter_id, date_trunc('hour', bucket, 'UTC')
        on conflict (parameter_id, bucket) do update set tenant_id = excluded.tenant_id, n = excluded.n,
          sum_v = excluded.sum_v, sum_sq = excluded.sum_sq, min_v = excluded.min_v, max_v = excluded.max_v""",
                t=s.tenant_id, a=a, b=b)
    return m, h


def refresh_range(s: TenantSession, start: datetime, end: datetime) -> RefreshResult:
    """Recompute the buckets of [start, end) from raw, in day chunks. Used by backfill for late rows; leaves the
    tenant's ``rolled_through`` alone."""
    a, b = floor_hour(start), floor_minute(end)
    mrows = hrows = 0
    while a < b:
        c = min(a + CHUNK, b)
        m, h = _recompute(s, a, c)
        mrows, hrows = mrows + m, hrows + h
        a = c
    return RefreshResult(rolled_through(s) or b, mrows, hrows)


def refresh_rollups(s: TenantSession, *, now: Optional[datetime] = None) -> RefreshResult:
    """Bring this tenant's rollups up to the start of the current minute. Safe to call at any rate and from many workers
    (the state row serialises them)."""
    t_now = floor_minute(_now(now))
    one_or_none(s, "select tenant_id from ts_rollup_state where tenant_id = :t for update", t=s.tenant_id)
    done = rolled_through(s)
    if done is None:
        start = floor_hour(t_now - timedelta(days=get_retention(s).raw_days))
    else:
        start = floor_hour(done - OVERLAP)
    start = max(start, floor_hour(t_now - MAX_CATCH_UP))
    mrows = hrows = 0
    a = start
    while a < t_now:
        c = min(a + CHUNK, t_now)
        m, h = _recompute(s, a, c)
        mrows, hrows = mrows + m, hrows + h
        a = c
    # monotonic: a late clock must never move the promise backwards
    new_through = max(t_now, done) if done else t_now
    execute(s, """
        insert into ts_rollup_state (tenant_id, rolled_through) values (:t, :r)
        on conflict (tenant_id) do update set rolled_through = excluded.rolled_through, updated_at = now()""",
            t=s.tenant_id, r=new_through)
    return RefreshResult(new_through, mrows, hrows)


def refresh_targets(s: ServiceSession) -> list[tuple[Any, Any]]:
    """(tenant_id, a member's user_id) for every tenant that has tags: who the worker refreshes, and as whom."""
    got = rows(s, """
        select t.tenant_id, (select m.user_id from tenant_member m where m.tenant_id = t.tenant_id
                             order by (m.role = 'owner') desc, m.user_id limit 1) as user_id
        from (select distinct tenant_id from process_parameter) t""")
    return [(r.tenant_id, r.user_id) for r in got if r.user_id is not None]
