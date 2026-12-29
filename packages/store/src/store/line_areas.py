"""Reads for the area filter (brief 346) and each person's "my area". The rule that splits a line is
rules.line_areas; this module only reads rows. Every query is tenant scoped by RLS."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import NamedTuple, Optional
from uuid import UUID

from .layout import areas as approved_areas
from .session import TenantSession
from ._sql import execute, require_visible, rows


class LineRef(NamedTuple):
    line_id: UUID
    name: str


def machine_ids(s: TenantSession, line_id: UUID) -> list[str]:
    """The line's machines, in the order the line lists them."""
    require_visible(s, "line", line_id)
    return [r.id for r in rows(s, "select id::text as id from machine where line_id = :l "
                                  "order by name, id", l=line_id)]


def lines_with_areas(s: TenantSession) -> list[LineRef]:
    """Lines with approved areas, by name (whether they are long enough is the rule's call)."""
    return [LineRef(r.id, r.name) for r in
            rows(s, "select l.id, l.name from line_area a join line l on l.id = a.line_id order by l.name, l.id")]


def my_area(s: TenantSession, line_id: UUID) -> Optional[str]:
    got = rows(s, "select area_id from line_my_area where line_id = :l and user_id = :u",
               l=line_id, u=s.user_id)
    return got[0].area_id if got else None


def set_my_area(s: TenantSession, line_id: UUID, area_id: Optional[str]) -> None:
    require_visible(s, "line", line_id)
    if area_id is None:
        execute(s, "delete from line_my_area where line_id = :l and user_id = :u", l=line_id, u=s.user_id)
    else:
        execute(s, "insert into line_my_area (line_id, user_id, tenant_id, area_id) values (:l, :u, :t, :a) "
                   "on conflict (line_id, user_id) do update set area_id = excluded.area_id, updated_at = now()",
                l=line_id, u=s.user_id, t=s.tenant_id, a=area_id)


_SOURCE_TABLES = {"stop": "downtime_event", "incident": "incident", "alarm": "alarm_event", "work_order": "work_order"}


def source_machines(s: TenantSession, sources: list[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """(source kind, source id) -> the machine of that record, for records that name one (a handover line)."""
    out: dict[tuple[str, str], str] = {}
    for kind, table in _SOURCE_TABLES.items():          # table names are this module's constants, never input
        ids = sorted({i for k, i in sources if k == kind})
        if ids:
            for r in rows(s, f"select id::text as id, machine_id::text as m from {table} "
                             "where id = any(cast(:ids as uuid[])) and machine_id is not null", ids=ids):
                out[(kind, r.id)] = r.m
    return out


def incident_machines(s: TenantSession, line_id: UUID) -> dict[str, str]:
    """incident id -> machine id, for the incidents of a line's machines."""
    return {r.id: r.m for r in rows(s, "select i.id::text as id, i.machine_id::text as m from incident i "
                                       "join machine mc on mc.id = i.machine_id where mc.line_id = :l", l=line_id)}


__all__ = ["incident_machines", "source_machines", "LineRef", "approved_areas", "lines_with_areas", "machine_ids", "my_area", "set_my_area"]


def machine_totals(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> dict[str | None, tuple[int, int, int]]:
    """Per machine of a line over [start, end): unplanned stops, their seconds clipped to the window, and scrap.

    Stops are timed as ``rules.downtime`` times the stop log (brief 364): one machine's overlapping time counts once and a
    stop still open runs to now. Added up in the database: a year of a 60 machine line is tens of thousands of rows.
    The key None is rows logged against the line itself.
    """
    require_visible(s, "line", line_id)
    out: dict[str | None, list[int]] = {}
    for r in rows(s, """
        select machine_id::text as machine_id, count(*) as n, sum(secs) as secs from (
          select machine_id, floor(extract(epoch from least(stop_at, :b)))::bigint
                 - floor(extract(epoch from greatest(started_at, :a, busy)))::bigint as secs
          from (select machine_id, started_at, stop_at, max(stop_at) over (
                  partition by machine_id order by started_at, id rows between unbounded preceding and 1 preceding) as busy
                from (select id, machine_id, started_at, case when is_open
                             then greatest(cast(:now as timestamptz), started_at) else ended_at end as stop_at
                      from downtime_counted where line_id = :l and not planned and started_at < :b
                             and (ended_at > :a or is_open)) e) w) t
        where secs > 0 group by machine_id""", l=line_id, a=start, b=end, now=datetime.now(timezone.utc)):
        out[r.machine_id] = [int(r.n), int(r.secs), 0]
    for r in rows(s, "select machine_id::text as machine_id, sum(scrap_count) as scrap from production_counted "
                     "where line_id = :l and started_at >= :a and started_at < :b group by machine_id",
                  l=line_id, a=start, b=end):
        out.setdefault(r.machine_id, [0, 0, 0])[2] = int(r.scrap)
    return {k: (v[0], v[1], v[2]) for k, v in out.items()}
