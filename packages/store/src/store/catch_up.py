"""A connection catching up after an outage (brief 363): one open row per connection while it sends what it kept.

The row says which stretch was waiting (`from_ts` to `reconnected_at`), how far the numbers have got (`upto`), what is
stored but not yet worked into them (`pending_from` to `pending_to`) and the two points the sending rate is measured
between. Read-only toward the plant: nothing here writes to a PLC, SCADA, historian or MES.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .connections import first_values
from .session import TenantSession
from .walkdowns import uuid7


@dataclass(frozen=True)
class CatchUp:
    id: UUID
    connection_id: UUID
    from_ts: datetime
    reconnected_at: datetime
    last_at: datetime
    upto: Optional[datetime] = None
    pending_from: Optional[datetime] = None
    pending_to: Optional[datetime] = None
    first_pos: Optional[datetime] = None
    first_at: Optional[datetime] = None
    last_pos: Optional[datetime] = None
    batches: int = 0
    ahead_from: Optional[datetime] = None
    done_at: Optional[datetime] = None


_COLS = ", ".join(f"c.{f.name}" for f in fields(CatchUp))
_CHANGING = ("upto", "pending_from", "pending_to", "first_pos", "first_at", "last_pos", "last_at", "batches", "ahead_from", "done_at")


def _row(r: Any) -> CatchUp:
    return CatchUp(**{f.name: getattr(r, f.name) for f in fields(CatchUp)})


def open_row(s: TenantSession, connection_id: UUID) -> Optional[CatchUp]:
    """The connection's unfinished catch-up, locked so a heartbeat and an upload cannot both work it out."""
    r = one_or_none(s, f"select {_COLS} from connection_catch_up c where c.connection_id = :c and c.done_at is null "
                       "for update", c=connection_id)
    return _row(r) if r is not None else None


def start(s: TenantSession, connection_id: UUID, *, from_ts: datetime, reconnected_at: datetime) -> CatchUp:
    execute(s, "insert into connection_catch_up (id, tenant_id, connection_id, from_ts, reconnected_at, last_at) "
               "values (:id, :t, :c, :a, :r, :r) on conflict (connection_id) where done_at is null do nothing",
            id=uuid7(), t=s.tenant_id, c=connection_id, a=from_ts, r=reconnected_at)
    row = open_row(s, connection_id)
    assert row is not None          # just written, or already open
    return row


def save(s: TenantSession, row: CatchUp) -> None:
    sets = ", ".join(f"{name} = :{name}" for name in _CHANGING)
    execute(s, f"update connection_catch_up set {sets} where id = :id", id=row.id,
            **{name: getattr(row, name) for name in _CHANGING})


def open_for_line(s: TenantSession, line_id: UUID) -> list[CatchUp]:
    """Unfinished catch-ups of the line's connections that are on."""
    return [_row(r) for r in rows(
        s, f"select {_COLS} from connection_catch_up c join connection n on n.id = c.connection_id "
           "where n.line_id = :l and n.status = 'on' and c.done_at is null order by c.reconnected_at limit 200",
        l=line_id)]


#: True for a machine (`{machine}`) whose connection is catching up and has not read its state since it came back.
#: Asks for the newest value only: through the view of both tables it read everything sent since the link came back, for
#: each look at the live page (30 s in a week's catch-up).
NOT_KNOWN_SQL = """exists (
    select 1 from signal_map sm
    join connection n on n.id = sm.connection_id and n.status = 'on'
    join connection_catch_up cu on cu.connection_id = sm.connection_id and cu.done_at is null
    where sm.machine_id = {machine} and sm.role = 'run_state' and not exists (
        select 1 from """ + first_values("sm.connection_id", "sm.address") + """ x where x.ts >= cu.reconnected_at))"""


def not_known(s: TenantSession, machine_ids: Sequence[UUID]) -> set[UUID]:
    """Machines whose state is "not known yet": the old one must not be shown as if it were current."""
    if not machine_ids:
        return set()
    got = rows(s, f"select m.id from machine m where m.id = any(cast(:ids as uuid[])) and "
                  f"{NOT_KNOWN_SQL.format(machine='m.id')}", ids=[str(m) for m in machine_ids])
    return {r.id for r in got}


__all__ = ["CatchUp", "NOT_KNOWN_SQL", "not_known", "open_for_line", "open_row", "save", "start"]
