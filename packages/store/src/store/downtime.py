"""The one read behind every downtime number (brief 357): a line's stop-log stops, its work orders, and how far
each record reaches. ``rules.downtime.choose`` picks between them; this package only reads (it cannot import rules).

An open live stop is stored with ``ended_at = started_at`` until it ends, so here it ends at ``now``: the live page,
the handover and the KPI page then count the same minutes.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

from ._sql import StoreNotFound, rows
from .kpis import MAX_READ, StoredEvent, _EV_COLS, _EV_FROM, _event
from .session import TenantSession

ORDER_LOOKBACK = timedelta(days=31)     # an order opened before the window can still run into it
MAX_LINES = 500


@dataclass(frozen=True)
class Order:
    id: UUID
    machine_id: UUID
    machine: str
    opened_at: datetime
    closed_at: Optional[datetime]
    failure_code: Optional[str]
    downtime_minutes: Optional[int]
    type: str
    description: Optional[str] = None


@dataclass(frozen=True)
class LineStops:
    """The attribute names are ``rules.downtime.LineRecords``'s."""
    events: list[StoredEvent] = field(default_factory=list)
    orders: list[Order] = field(default_factory=list)
    log_first: Optional[datetime] = None
    log_until: Optional[datetime] = None
    orders_first: Optional[datetime] = None
    orders_until: Optional[datetime] = None
    open_ids: frozenset = frozenset()       # stops still open: they end at ``now`` here, not where they are stored


# The stop log is being kept up to the latest of: its last stop, the last production row (the same MES export or
# collector writes both) and a live connection's last word. Each is one index probe on the line.
_EXTENT = """
select l.id as line_id,
       (select e.started_at from downtime_event e where e.line_id = l.id order by e.started_at limit 1) as log_first,
       greatest(
         (select case when e.is_open then cast(:now as timestamptz) else e.ended_at end from downtime_event e
           where e.line_id = l.id order by e.started_at desc limit 1),
         (select r.ended_at from production_run r where r.line_id = l.id order by r.started_at desc limit 1),
         (select max(c.last_seen) from connection c where c.line_id = l.id and c.status = 'on')) as log_until,
       w.first as orders_first, w.until as orders_until
from unnest(cast(:ids as uuid[])) as ids(id)
join line l on l.id = ids.id
left join lateral (
  select min(o.opened_at) as first, max(o.opened_at) as until
  from work_order o join machine m on m.id = o.machine_id
  where m.line_id = l.id and o.opened_at is not null) w on true
"""

# The extents and the window's work orders in one statement: one row per order, one row for a line with none.
_WITH_ORDERS = f"""
with ext as ({_EXTENT})
select ext.*, w.id, w.machine_id, w.machine, w.opened_at, w.closed_at, w.failure_code, w.downtime_minutes, w.wo_type,
       w.description
from ext left join lateral (
  select o.id, o.machine_id, m.name as machine, o.opened_at, o.closed_at, o.failure_code, o.downtime_minutes,
         o.wo_type, o.description
  from work_order o join machine m on m.id = o.machine_id
  where m.line_id = ext.line_id and o.opened_at >= :a and o.opened_at < :b
  order by o.opened_at, o.id limit :n) w on true
order by w.opened_at, w.id
"""


def records(s: TenantSession, line_ids: Sequence[UUID], start: datetime, end: datetime, *,
            now: Optional[datetime] = None) -> dict[UUID, LineStops]:
    """Both records of each visible line for [start, end). A line the tenant cannot see is absent (RLS)."""
    ids = list(line_ids)[:MAX_LINES]
    if not ids:
        return {}
    now = now or datetime.now(timezone.utc)
    out: dict[UUID, LineStops] = {}
    for r in rows(s, _WITH_ORDERS, ids=ids, now=now, a=start - ORDER_LOOKBACK, b=end, n=MAX_READ):
        line = out.get(r.line_id)
        if line is None:
            line = out[r.line_id] = LineStops(log_first=r.log_first, log_until=r.log_until,
                                              orders_first=r.orders_first, orders_until=r.orders_until)
        if r.id is not None:
            line.orders.append(Order(r.id, r.machine_id, r.machine, r.opened_at, r.closed_at, r.failure_code,
                                     r.downtime_minutes, r.wo_type, r.description))
    opened: dict[UUID, set] = {}
    got = rows(s, f"select {_EV_COLS}, e.is_open {_EV_FROM} where e.line_id = any(:ids) and e.started_at < :b "
                  "and (e.ended_at > :a or (e.is_open and :now > :a)) order by e.started_at, e.id limit :n",
               ids=ids, a=start, b=end, now=now, n=MAX_READ)
    for r in got:
        e = _event(r)
        if r.is_open:
            e = replace(e, ended_at=max(now, e.started_at))
            opened.setdefault(r.line_id, set()).add(e.id)
        if r.line_id in out:
            out[r.line_id].events.append(e)
    for line_id, open_ids in opened.items():
        if line_id in out:
            out[line_id] = replace(out[line_id], open_ids=frozenset(open_ids))
    return out


def extents(s: TenantSession, line_id: UUID, *, now: Optional[datetime] = None) -> LineStops:
    """How far each of a line's records reaches, with no stops loaded: enough for ``rules.downtime`` to say which
    record a window is counted from, when the adding up is done in the database. 404 for another tenant's line."""
    for r in rows(s, _EXTENT, ids=[line_id], now=now or datetime.now(timezone.utc)):
        return LineStops(log_first=r.log_first, log_until=r.log_until, orders_first=r.orders_first,
                         orders_until=r.orders_until)
    raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})


def line_records(s: TenantSession, line_id: UUID, start: datetime, end: datetime, *,
                 now: Optional[datetime] = None) -> LineStops:
    """``records`` for one line; 404 for another tenant's line (RLS hides it, so it is simply not there)."""
    got = records(s, [line_id], start, end, now=now).get(line_id)
    if got is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    return got


__all__ = ["LineStops", "ORDER_LOOKBACK", "Order", "extents", "line_records", "records"]
