"""Backfill from the edge buffer (brief 283) into the right partitions, without duplicates (brief 293).

After an outage the collector replays its buffer. Those samples are late but valid: they are stored with ``late = true``
in the day partition of their own timestamp (created if needed), a sample already stored for the same parameter and
timestamp is counted as a duplicate and never overwritten (first value wins, like a live upload), samples older than the
tenant's raw retention are counted as expired and not stored, and the minute and hour buckets they fall in are recomputed
so charts and KPIs include them.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from .._sql import execute
from ..live import SampleIn, _check_kind, _clean_samples, _lock_source
from ..process_params import _ensure_parameters
from ..session import TenantSession
from .partitions import ensure_partitions
from .rollups import refresh_range, rolled_through
from .settings import get_retention


@dataclass(frozen=True)
class BackfillResult:
    received: int
    inserted: int
    duplicates: int
    expired: int
    first_ts: Optional[datetime]
    last_ts: Optional[datetime]
    source_id: Optional[UUID] = None
    parameters: Optional[dict[str, UUID]] = None


def backfill_samples(s: TenantSession, kind: str, machine_id: UUID, samples: Sequence[SampleIn], *,
                     now: Optional[datetime] = None) -> BackfillResult:
    """Store replayed samples for a machine. Idempotent: replaying the same batch inserts nothing the second time."""
    _check_kind(kind)
    clean = _clean_samples(samples)
    t_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    oldest = t_now - timedelta(days=get_retention(s).raw_days)

    first: dict[tuple[str, datetime], SampleIn] = {}
    for x in clean:
        first.setdefault((x.tag, x.ts), x)
    src = _lock_source(s, kind, machine_id)
    keep = [x for x in first.values() if x.ts >= oldest]
    expired = len(first) - len(keep)
    if not keep:
        return BackfillResult(len(clean), 0, len(clean) - len(first), expired, None, None, src.id, {})

    lo, hi = min(x.ts for x in keep), max(x.ts for x in keep)
    ensure_partitions(s, lo, hi)
    units: dict[str, Optional[str]] = {}
    for x in keep:
        if units.get(x.tag) is None:
            units[x.tag] = x.unit
    ids = _ensure_parameters(s, machine_id, list(units.items()))

    inserted = 0
    by_tag: dict[str, list[SampleIn]] = {}
    for x in keep:
        by_tag.setdefault(x.tag, []).append(x)
    for tag, batch in by_tag.items():
        batch.sort(key=lambda x: x.ts)
        inserted += execute(s, """
            insert into tag_reading (tenant_id, parameter_id, ts, value, source, live_source_id, late)
            select :t, :p, u.ts, u.v, :k, :src, true
            from unnest(cast(:ts as timestamptz[]), cast(:vs as double precision[])) as u(ts, v)
            on conflict (parameter_id, ts) do nothing""",
                            t=s.tenant_id, p=ids[tag], k=kind, src=src.id, ts=[x.ts for x in batch],
                            vs=[x.value for x in batch])

    done = rolled_through(s)
    if inserted and done is not None and lo < done:
        refresh_range(s, lo, min(hi + timedelta(minutes=1), done))
    return BackfillResult(len(clean), inserted, len(keep) - inserted + (len(clean) - len(first)), expired, lo, hi, src.id, ids)
