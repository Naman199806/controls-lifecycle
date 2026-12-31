"""Parts made while a stretch was not read (brief 383). Written with the hours around them
(``connections.replace_derived``); the one read behind every page that shows parts for a shift or longer.

``rules.signals.parts_not_read`` says which of these rows a shift, a day or a run holds. A row in time the plant's own
export fills is left out: its parts are already counted there (brief 373).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID

from . import one_source
from ._sql import require_visible, rows
from .session import TenantSession

MAX_ROWS = 5_000


@dataclass(frozen=True)
class Row:
    machine_id: str
    start: datetime
    end: datetime
    good: int
    reject: int
    at_least: bool


def for_line(s: TenantSession, line_id: UUID, start: datetime, end: datetime,
             machine_id: Optional[UUID] = None) -> list[Row]:
    """The stretches of a line (or one machine) that touch [start, end), oldest first. 404 for another tenant's line."""
    require_visible(s, "line", line_id)
    got = rows(s, "select machine_id::text as machine_id, from_ts, to_ts, "
                  "coalesce(sum(parts) filter (where role = 'good'), 0)::int as good, "
                  "coalesce(sum(parts) filter (where role = 'reject'), 0)::int as reject, bool_or(at_least) as at_least "
                  "from parts_not_read where line_id = :l and to_ts > :a and from_ts < :b "
                  "and (cast(:m as uuid) is null or machine_id = cast(:m as uuid)) "
                  "group by machine_id, from_ts, to_ts order by from_ts, to_ts limit :n",
               l=line_id, a=start, b=end, m=machine_id, n=MAX_ROWS)
    if not got:
        return []
    filled = one_source.export_time(s, line_id, min(r.from_ts for r in got), max(r.to_ts for r in got))
    return [Row(r.machine_id, r.from_ts, r.to_ts, r.good, r.reject, bool(r.at_least)) for r in got
            if not any(r.from_ts < y and r.to_ts > x for x, y in filled)]


__all__ = ["Row", "for_line"]
