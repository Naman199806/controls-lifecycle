"""One source at a time (brief 373): what counts on a line, and a person's choice of the export for a stretch.

The rule itself is in migration ``0373_one_source.sql``: every number reads ``production_counted`` and
``downtime_counted`` instead of the tables. Here are only the reads a page needs to say which source it shows, and the
choices (never deleted: undoing keeps the row, with who undid it). Writes nothing toward the plant.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID

from ._sql import execute, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

MAX_CHOICES = 200
MAX_PIECES = 5_000


@dataclass(frozen=True)
class Choice:
    id: UUID
    start: datetime
    end: datetime
    reason: str
    chosen_by: str
    created_at: datetime
    undone_at: Optional[datetime]
    undone_by: Optional[str]


# The counted rows of the window, per source, joined where they touch and cut to the window.
_PIECES = """
select q.source, lower(u.u) as a, upper(u.u) as b
from (
  select case when x.live then 'live' else 'export' end as source,
         range_agg(tstzrange(x.started_at, x.ended_at, '[]')) as m
  from (
    select connection_id is not null as live, started_at, ended_at from production_counted
    where line_id = :l and started_at < :b and ended_at > :a
    union all
    select source <> 'file', started_at, ended_at from downtime_counted
    where line_id = :l and started_at < :b and ended_at > :a) x
  group by x.live) q
cross join lateral unnest(q.m * tstzmultirange(tstzrange(:a, :b))) as u(u)
order by 2, 3 limit :n
"""


def pieces(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[tuple[str, datetime, datetime]]:
    """(source, start, end) of what counts in [start, end). 404 for another tenant's line."""
    require_visible(s, "line", line_id)
    return [(r.source, r.a, r.b) for r in rows(s, _PIECES, l=line_id, a=start, b=end, n=MAX_PIECES)]


def export_present(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> bool:
    """Whether the plant's export has anything in [start, end), counted or not."""
    require_visible(s, "line", line_id)
    return bool(rows(s, "select 1 from production_run where line_id = :l and connection_id is null and started_at < :b "
                        "and ended_at > :a union all select 1 from downtime_event where line_id = :l and "
                        "source = 'file' and started_at < :b and ended_at > :a limit 1", l=line_id, a=start, b=end))


def export_time(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """The time of [start, end) in which the export counts on a line that has both sources; empty otherwise."""
    return [(r.a, r.b) for r in rows(
        s, "select lower(u) as a, upper(u) as b from export_time_by_line() m, "
           "unnest((m.runs + m.stops) * tstzmultirange(tstzrange(:a, :b))) u where m.line_id = :l order by 1", l=line_id, a=start, b=end)]


def choices(s: TenantSession, line_id: UUID) -> list[Choice]:
    """A line's choices, newest first, undone ones included."""
    require_visible(s, "line", line_id)
    return [Choice(r.id, r.from_ts, r.to_ts, r.reason, r.chosen_by, r.created_at, r.undone_at, r.undone_by)
            for r in rows(s, "select id, from_ts, to_ts, reason, chosen_by, created_at, undone_at, undone_by "
                             "from line_source_choice where line_id = :l order by id desc limit :n",
                          l=line_id, n=MAX_CHOICES)]


def choose_export(s: TenantSession, line_id: UUID, start: datetime, end: datetime, *, reason: str, name: str) -> UUID:
    """Count the export for [start, end). Refused where the export has nothing: the numbers would only go empty."""
    require_visible(s, "line", line_id)
    reason, name = reason.strip(), name.strip()
    if not reason or not name or len(reason) > 500 or len(name) > 120:
        raise StoreInvalidInput("a name and a reason are needed", details={"field": "reason" if name else "name"})
    if end <= start:
        raise StoreInvalidInput("the end must be after the start", details={"field": "to"})
    if not export_present(s, line_id, start, end):
        raise StoreInvalidInput("the export has nothing in this stretch", details={"field": "from"})
    new = uuid7()
    execute(s, "insert into line_source_choice (id, tenant_id, line_id, from_ts, to_ts, reason, chosen_by, created_by) "
               "values (:id, :t, :l, :a, :b, :r, :n, :u)",
            id=new, t=s.tenant_id, l=line_id, a=start, b=end, r=reason, n=name, u=s.user_id)
    return new


def undo(s: TenantSession, line_id: UUID, choice_id: UUID, *, name: str) -> None:
    require_visible(s, "line", line_id)
    name = name.strip()
    if not name or len(name) > 120:
        raise StoreInvalidInput("a name is needed", details={"field": "name"})
    if not execute(s, "update line_source_choice set undone_at = now(), undone_by = :n "
                      "where id = :id and line_id = :l and undone_at is null", id=choice_id, l=line_id, n=name):
        raise StoreNotFound(f"choice {choice_id} not found",
                            details={"table": "line_source_choice", "id": str(choice_id)})


__all__ = ["Choice", "MAX_CHOICES", "choices", "choose_export", "export_present", "export_time", "pieces", "undo"]
