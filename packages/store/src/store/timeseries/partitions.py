"""Day partitions of ``process_sample`` and month partitions of ``ts_minute`` (brief 293).

A tenant session cannot run DDL, so the work is done by security-definer functions from migration 0293 that only create
partitions inside a bounded window (70 days back, 14 ahead for raw; 30 months back, 2 ahead for minute rollups).
Raw readings that arrive for a day with no partition yet land in ``process_sample_default`` and are moved into the day's
partition the moment it is created, so a missed "ahead" run never loses or strands data.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .._sql import one_or_none, rows
from ..session import ServiceSession, TenantSession

AHEAD_DAYS = 7


def _utc(ts: datetime | None) -> datetime:
    ts = ts or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return ts.astimezone(timezone.utc)


def ensure_partitions(s: TenantSession | ServiceSession, start: datetime, end: datetime) -> int:
    """Create the day partitions covering [start, end]. Returns how many were created (0 when all exist)."""
    return int(one_or_none(s, "select ts_ensure_partitions(:a, :b) as n", a=_utc(start), b=_utc(end)).n)


def ensure_ahead(s: TenantSession | ServiceSession, *, days: int = AHEAD_DAYS, now: datetime | None = None) -> int:
    """Create today's partition and the next ``days`` (the worker runs this daily), plus the minute-rollup months."""
    t = _utc(now)
    made = ensure_partitions(s, t - timedelta(days=1), t + timedelta(days=days))
    return made + int(one_or_none(s, "select ts_ensure_minute_partitions(:a, :b) as n",
                                  a=t - timedelta(days=1), b=t + timedelta(days=days)).n)


def ensure_minute_partitions(s: TenantSession | ServiceSession, start: datetime, end: datetime) -> int:
    return int(one_or_none(s, "select ts_ensure_minute_partitions(:a, :b) as n", a=_utc(start), b=_utc(end)).n)


def list_partitions(s: TenantSession | ServiceSession, parent: str = "process_sample") -> list[str]:
    """Partition table names of ``process_sample`` or ``ts_minute``, oldest first (the default partition last)."""
    if parent not in ("process_sample", "ts_minute"):
        raise ValueError("parent must be process_sample or ts_minute")
    got = rows(s, """
        select c.relname from pg_inherits i join pg_class c on c.oid = i.inhrelid
        where i.inhparent = cast(:p as regclass) order by (c.relname like '%default') , c.relname""", p=parent)
    return [r.relname for r in got]
