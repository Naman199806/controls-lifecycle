"""A source's clock (brief 366): the correction a person accepted, and what is said about the clocks of a line.

The measurement and the verdict live on the connection (``connection.health['clock']``, judged by
``rules.source_clock`` in the API). A correction is a row here; numbers are worked out with it and no stored value is
changed. Read-only toward plant systems: no clock is ever set.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from . import audit
from ._sql import execute, one_or_none, require_visible, rows
from .connections import _json
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

MAX_CONNECTIONS = 100
_COLS = "id, connection_id, seconds, from_ts, until_ts, accepted_by, accepted_at"


@dataclass(frozen=True)
class CorrectionRow:
    id: UUID
    connection_id: UUID
    seconds: float
    from_ts: datetime
    until_ts: Optional[datetime]
    accepted_by: Optional[UUID]
    accepted_at: datetime


@dataclass(frozen=True)
class SourceClock:
    connection_id: UUID
    label: str
    line_id: UUID
    clock: Optional[dict[str, Any]]                  # the judged state; None: no heartbeat has said anything
    machines: tuple[tuple[UUID, str], ...]
    correction: Optional[CorrectionRow]


def _row(r: Any) -> CorrectionRow:
    return CorrectionRow(r.id, r.connection_id, float(r.seconds), r.from_ts, r.until_ts, r.accepted_by, r.accepted_at)


def active(s: TenantSession, connection_id: UUID) -> Optional[CorrectionRow]:
    r = one_or_none(s, f"select {_COLS} from clock_correction where connection_id = :c and undone_at is null",
                    c=connection_id)
    return None if r is None else _row(r)


def _audit(s: TenantSession, action: str, row: CorrectionRow) -> None:
    line = one_or_none(s, "select line_id from connection where id = :c", c=row.connection_id)
    audit.record(s, action, source="app", line_id=None if line is None else line.line_id, target_table="connection",
                 target_id=str(row.connection_id),
                 detail={"seconds": row.seconds, "from": row.from_ts.isoformat(),
                         "until": None if row.until_ts is None else row.until_ts.isoformat()})


def accept(s: TenantSession, connection_id: UUID, seconds: float, from_ts: datetime) -> CorrectionRow:
    """Keep a correction for the source. One at a time: undo the old one first."""
    require_visible(s, "connection", connection_id)
    if active(s, connection_id) is not None:
        raise StoreInvalidInput("this source already has a correction: undo it first", details={"field": "seconds"})
    execute(s, "insert into clock_correction (id, tenant_id, connection_id, seconds, from_ts, accepted_by) "
               "values (:id, :t, :c, :s, :f, :u)",
            id=uuid7(), t=s.tenant_id, c=connection_id, s=seconds, f=from_ts, u=s.user_id)
    row = active(s, connection_id)
    assert row is not None
    _audit(s, "clock_correction.accepted", row)
    return row


def _open(s: TenantSession, connection_id: UUID) -> CorrectionRow:
    require_visible(s, "connection", connection_id)
    row = active(s, connection_id)
    if row is None:
        raise StoreNotFound(f"connection {connection_id} has no clock correction",
                            details={"table": "clock_correction", "id": str(connection_id)})
    return row


def end(s: TenantSession, connection_id: UUID, until_ts: datetime) -> CorrectionRow:
    """The clock was set right at the plant at `until_ts`: the correction stops there and stays for the time before."""
    row = _open(s, connection_id)
    if until_ts <= row.from_ts:
        raise StoreInvalidInput("the correction cannot end before it starts", details={"field": "until"})
    execute(s, "update clock_correction set until_ts = :u where id = :id", u=until_ts, id=row.id)
    done = active(s, connection_id)
    assert done is not None
    _audit(s, "clock_correction.ended", done)
    return done


def undo(s: TenantSession, connection_id: UUID) -> CorrectionRow:
    """One step: the source's numbers go back to its own times."""
    row = _open(s, connection_id)
    execute(s, "update clock_correction set undone_at = now(), undone_by = :u where id = :id", u=s.user_id, id=row.id)
    _audit(s, "clock_correction.undone", row)
    return row


def clocks(s: TenantSession, *, line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None) -> list[SourceClock]:
    """The sources of one line, or those that feed one machine."""
    if (line_id is None) == (machine_id is None):
        raise StoreInvalidInput("give a line or a machine", details={"field": "line_id"})
    if line_id is not None:
        require_visible(s, "line", line_id)
        where, params = "c.line_id = :x", {"x": line_id}
    else:
        require_visible(s, "machine", machine_id)
        where = "exists (select 1 from signal_map m where m.connection_id = c.id and m.machine_id = :x)"
        params = {"x": machine_id}
    conns = rows(s, f"select c.id, c.endpoint_label, c.line_id, c.health from connection c where {where} "
                    "order by c.id limit :n", n=MAX_CONNECTIONS, **params)
    ids = [c.id for c in conns]
    if not ids:
        return []
    machines: dict[UUID, list[tuple[UUID, str]]] = {}
    for r in rows(s, "select distinct m.connection_id, m.machine_id, mc.name from signal_map m join machine mc "
                     "on mc.id = m.machine_id where m.connection_id = any(:ids) order by mc.name", ids=ids):
        machines.setdefault(r.connection_id, []).append((r.machine_id, r.name))
    fixes = {r.connection_id: _row(r) for r in rows(
        s, f"select {_COLS} from clock_correction where connection_id = any(:ids) and undone_at is null", ids=ids)}
    return [SourceClock(c.id, c.endpoint_label, c.line_id, _json(c.health, {}).get("clock"),
                        tuple(machines.get(c.id, ())), fixes.get(c.id)) for c in conns]


__all__ = ["CorrectionRow", "SourceClock", "accept", "active", "clocks", "end", "undo"]
