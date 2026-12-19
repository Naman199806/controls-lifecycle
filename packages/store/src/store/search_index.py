"""Set-based reads for pages that used to ask once per machine (brief 220): the same rows, in the same order, as the
per-machine list functions (devices.list_by_machine, alarm_maps.list_map, work_orders.list_by_machine), for many
machines in one query. Everything goes through the caller's tenant session, so row-level security applies as before.
"""
from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from . import alarm_maps, devices, fault_codes, machines, work_orders
from ._sql import paged_by_id, require_visible, rows
from .models import StoredDevice
from .pagination import Page
from .session import TenantSession

MAX_ALARMS_PER_MACHINE = 500
MAX_ORDERS_PER_MACHINE = 100


def plant_devices(s: TenantSession, plant_id: UUID, cursor: str | None = None,
                  limit: int | None = None) -> Page[StoredDevice]:
    """Every device on every machine of one plant, by id, a page at a time."""
    require_visible(s, "plant", plant_id)
    where = ["machine_id in (select m.id from machine m join line l on l.id = m.line_id where l.plant_id = :p)"]
    return paged_by_id(s, "plant_device", devices._SELECT, where, {"p": plant_id}, cursor, limit, devices._map)


def devices_for_machines(s: TenantSession, machine_ids: Sequence[UUID]) -> list[StoredDevice]:
    if not machine_ids:
        return []
    got = rows(s, devices._SELECT + " where machine_id = any(:ids) order by machine_id, id", ids=list(machine_ids))
    return [devices._map(r) for r in got]


def alarms_for_machines(s: TenantSession, machine_ids: Sequence[UUID]) -> dict[UUID, list]:
    """The first 500 alarm-map rows of each machine, in alarm-number order."""
    if not machine_ids:
        return {}
    sort = "lpad(coalesce(substring(alarm_number from '^[0-9]{1,18}$'), ''), 18, '0') || '|' || alarm_number"
    got = rows(s, f"select * from (select {alarm_maps._MAP_COLS}, row_number() over (partition by machine_id "
                  f"order by {sort}) as rn from alarm_map where machine_id = any(:ids)) x "
                  "where rn <= :n order by machine_id, rn", ids=list(machine_ids), n=MAX_ALARMS_PER_MACHINE)
    out: dict[UUID, list] = {}
    for r in got:
        out.setdefault(r.machine_id, []).append(alarm_maps._map_row(r))
    return out


def open_orders_for_machines(s: TenantSession, machine_ids: Sequence[UUID]) -> list:
    """The still-open work orders among each machine's newest 100 (what the search palette shows)."""
    if not machine_ids:
        return []
    got = rows(s, f"select x.* from unnest(cast(:ids as uuid[])) with ordinality as k(machine_id, ord) "
                  f"cross join lateral (select {work_orders._COLS} {work_orders._FROM} "
                  "where w.machine_id = k.machine_id and w.opened_at is not null "
                  "order by w.opened_at desc, w.id desc limit :n) x "
                  "where x.closed_at is null order by k.ord, x.opened_at desc, x.id desc",
               ids=list(machine_ids), n=MAX_ORDERS_PER_MACHINE)
    return [work_orders._map(r) for r in got]


def machines_for_lines(s: TenantSession, line_ids: Sequence[UUID], cap: int) -> list:
    """The machines of each line, lines in the order given, each line's by id, the first ``cap`` in all: what a
    ``machines.list`` call per line gave, in one query."""
    if not line_ids or cap <= 0:
        return []
    got = rows(s, "select m.id, m.line_id, m.name, m.criticality, m.downtime_cost_per_hour, m.category, m.oem, m.model "
                  "from machine m join unnest(cast(:ids as uuid[])) with ordinality as k(line_id, ord) "
                  "on k.line_id = m.line_id order by k.ord, m.id limit :n", ids=list(line_ids), n=cap)
    return [machines._map(r) for r in got]


def faults_for_machines(s: TenantSession, machine_ids: Sequence[UUID]) -> dict[UUID, list]:
    """``fault_codes.list_for_machine`` for many machines in one query (a machine's own rows and its model's, by
    code). Machines without any are absent."""
    if not machine_ids:
        return {}
    got = rows(s, "select k.machine_id as for_machine, f.id, f.machine_id, f.oem, f.model, f.code, f.code_key, "
                  "f.meaning, f.causes, f.remedy, f.source_document_id, f.page, f.line, f.quote, f.origin, "
                  "f.extraction_id, f.confirmed_by, f.created_at, d.filename "
                  "from unnest(cast(:ids as uuid[])) with ordinality as k(machine_id, ord) "
                  "join machine m on m.id = k.machine_id "
                  "join fault_code f on (f.machine_id = m.id or (f.model is not null and lower(f.model) = "
                  "lower(nullif(m.model, '')) and lower(coalesce(f.oem, '')) = lower(coalesce(nullif(m.oem, ''), '')))) "
                  "left join document d on d.id = f.source_document_id "
                  "order by k.ord, f.code_key, f.created_at, f.id", ids=list(machine_ids))
    out: dict[UUID, list] = {}
    for r in got:
        bucket = out.setdefault(r.for_machine, [])
        if len(bucket) < fault_codes.MAX_LIBRARY:
            bucket.append(fault_codes._row(r))
    return out


def part_orders_for_machines(s: TenantSession, machine_ids: Sequence[UUID], since, until) -> list:
    """Work orders of these machines that name a part and were closed (else opened) in [since, until): one query
    where the what-changed page asked once per machine."""
    if not machine_ids:
        return []
    got = rows(s, f"select {work_orders._COLS} {work_orders._FROM} where w.machine_id = any(:ids) "
                  "and w.raw_part_ref is not null and coalesce(w.closed_at, w.opened_at) >= :a "
                  "and coalesce(w.closed_at, w.opened_at) < :b order by w.machine_id, w.opened_at desc, w.id desc",
               ids=list(machine_ids), a=since, b=until)
    return [work_orders._map(r) for r in got]
