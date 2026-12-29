"""Line readiness (brief 126): read-only counts that ``rules.readiness`` turns into a score.

One function, ``line_facts``, runs a handful of SELECTs for one line and returns plain counts per machine plus a few
line-level flags. It never writes. Scoring, ranking and wording live in ``rules.readiness`` (deterministic); this
module only measures what exists:

* manual: a ``document`` of kind ``manual`` linked to the machine whose status is ``parsed`` (answers can cite it).
* PLC project: any ``plc_version`` for the machine.
* parts: ``device`` rows on the machine; matched = has a ``catalog_part``; stocked = matched and the catalog part has
  a ``storeroom_item`` with quantity above zero AND a shelf location (``bin``).
* faults: work orders (opened_at, else opened_on) plus unplanned downtime events; months = distinct calendar months.
* guide: a ``library_item`` on the machine with a released revision (line main).
* KPI feed: a ``connection`` on the line that is mapped or on, or a live source on one of its machines.
* stewards: ``line_steward`` owner and backup (brief 121).

Read-only toward plant systems; tenant RLS applies to every query.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from ._sql import one_or_none, rows
from .errors import StoreNotFound
from .session import TenantSession

MAX_MACHINES = 500


@dataclass(frozen=True)
class MachineCounts:
    machine_id: UUID
    name: str
    has_manual: bool = False
    has_plc: bool = False
    parts_total: int = 0
    parts_matched: int = 0
    parts_stocked: int = 0
    fault_events: int = 0
    fault_months: int = 0
    has_guide: bool = False


@dataclass(frozen=True)
class LineCounts:
    line_id: UUID
    line_name: str
    machines: list[MachineCounts] = field(default_factory=list)
    kpi_feed: bool = False
    steward_owner: bool = False
    steward_backup: bool = False
    fault_months: int = 0


_EVENTS = """
with ev as (
  select machine_id, to_char(coalesce(opened_at, opened_on::timestamptz) at time zone 'UTC', 'YYYY-MM') as mon
    from work_order where machine_id = any(:ids)
  union all
  select machine_id, to_char(started_at at time zone 'UTC', 'YYYY-MM')
    from downtime_counted where machine_id = any(:ids) and not planned
)
"""
_FAULTS = _EVENTS + "select machine_id, count(*) as events, count(distinct mon) as months from ev group by machine_id"
_MONTHS = _EVENTS + "select count(distinct mon) as n from ev"

_PARTS = """
select d.machine_id, count(*) as total, count(d.catalog_part_id) as matched,
       count(*) filter (where d.catalog_part_id is not null and exists (
         select 1 from storeroom_item si
          where si.catalog_part_id = d.catalog_part_id and si.quantity > 0
            and si.bin is not null and btrim(si.bin) <> '')) as stocked
  from device d where d.machine_id = any(:ids) group by d.machine_id
"""


def line_facts(s: TenantSession, line_id: UUID) -> LineCounts:
    """Counts for one line. Raises StoreNotFound when the line is not visible to the caller's tenant."""
    line = one_or_none(s, "select id, name from line where id = :l", l=line_id)
    if line is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    ms = rows(s, "select id, name from machine where line_id = :l order by name, id limit :n",
              l=line_id, n=MAX_MACHINES)
    ids = [m.id for m in ms]

    manual = {r.machine_id for r in rows(
        s, "select distinct machine_id from document where kind = 'manual' and status = 'parsed' "
           "and machine_id = any(:ids)", ids=ids)}
    plc = {r.machine_id for r in rows(
        s, "select distinct machine_id from plc_version where machine_id = any(:ids)", ids=ids)}
    guide = {r.machine_id for r in rows(
        s, "select distinct machine_id from library_item where machine_id = any(:ids) "
           "and current_revision_id is not null", ids=ids)}
    parts = {r.machine_id: (r.total, r.matched, r.stocked) for r in rows(s, _PARTS, ids=ids)}
    faults = {r.machine_id: (r.events, r.months) for r in rows(s, _FAULTS, ids=ids)}
    months = one_or_none(s, _MONTHS, ids=ids).n if ids else 0

    kpi = bool(ids) and (
        one_or_none(s, "select 1 from connection where line_id = :l and status in ('mapped', 'on')", l=line_id)
        is not None
        or one_or_none(s, "select 1 from live_source where machine_id = any(:ids) limit 1", ids=ids) is not None)
    roles = {r.role for r in rows(s, "select distinct role from line_steward where line_id = :l", l=line_id)}

    out = []
    for m in ms:
        total, matched, stocked = parts.get(m.id, (0, 0, 0))
        events, mon = faults.get(m.id, (0, 0))
        out.append(MachineCounts(m.id, m.name, m.id in manual, m.id in plc, total, matched, stocked, events, mon,
                                 m.id in guide))
    return LineCounts(line.id, line.name, out, kpi, "owner" in roles, "backup" in roles, months)


__all__ = ["LineCounts", "MachineCounts", "line_facts"]
