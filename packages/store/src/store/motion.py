"""Good-part counters of one line, read from its live connections' stored values (brief 341). Read only, bounded,
tenant scoped (RLS). Only a counter a person mapped (``signal_map`` role ``good_count``) on a connection that is on."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import rows
from .session import TenantSession

MAX_COUNTERS = 200


@dataclass(frozen=True)
class Counter:
    machine_id: UUID
    connection_id: UUID
    address: str
    last_seen: Optional[datetime]
    health: dict[str, Any]                  # the connection's newest heartbeat
    run_value: Optional[str]                # the newest run-state reading of the same machine, when one is mapped
    run_params: dict[str, Any]


def _obj(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else json.loads(v or "{}")


def counters(s: TenantSession, line_id: UUID) -> list[Counter]:
    got = rows(s, """
        select g.machine_id, g.connection_id, g.address, g.last_seen, c.health, r.last_value as run_value,
               r.params as run_params
        from signal_map g
        join connection c on c.id = g.connection_id
        left join signal_map r on r.connection_id = g.connection_id and r.machine_id = g.machine_id
             and r.role = 'run_state'
        where c.line_id = :l and c.status = 'on' and g.role = 'good_count'
        order by g.machine_id, g.last_seen desc nulls last limit :n""", l=line_id, n=MAX_COUNTERS)
    return [Counter(r.machine_id, r.connection_id, r.address, r.last_seen, _obj(r.health), r.run_value,
                    _obj(r.run_params)) for r in got]


def readings(s: TenantSession, connection_id: UUID, address: str, start: datetime,
             end: datetime) -> list[tuple[datetime, float]]:
    """The last reading of each minute of [start, end), oldest first: one index look-up a minute, however often the
    collector reads."""
    got = rows(s, """
        select x.ts, x.value_num
        from generate_series(cast(:a as timestamptz), cast(:b as timestamptz), interval '1 minute') as g(at)
        cross join lateral (
            select ts, value_num from connection_signal
            where connection_id = :c and address = :ad and ts >= g.at and ts < g.at + interval '1 minute'
              and ts < :b and value_num is not null
            order by ts desc limit 1) x
        order by x.ts""", c=connection_id, ad=address, a=start, b=end)
    return [(r.ts, float(r.value_num)) for r in got]


__all__ = ["Counter", "counters", "readings"]
