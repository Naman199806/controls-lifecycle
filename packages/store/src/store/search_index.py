"""Set-based reads for pages that used to ask once per machine (brief 220): the same rows, in the same order, as the
per-machine list functions (devices.list_by_machine, alarm_maps.list_map, work_orders.list_by_machine), for many
machines in one query. Everything goes through the caller's tenant session, so row-level security applies as before.
"""
from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from . import alarm_maps, devices, work_orders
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
