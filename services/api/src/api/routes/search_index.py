"""Bulk reads behind the search palette and the plant page (brief 220). Read-only.

GET /search/index                what the palette shows, in one request (it used to make about 200)
GET /plants/{plant_id}/devices   every device of a plant, paged (the plant page used to ask once per machine)

The rows, their order and the caps are those of the per-item list endpoints the web used before.
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from ..db import tenant_db
from ..deps import require
from ..schemas.machines import DevicePage, MachineOut, StoredDeviceOut, device_out, machine_out
from ..schemas.plants import LineOut, PlantOut, line_out, plant_out
from .hmi import AlarmRowOut, _row_out
from .troubleshoot import FaultCodeOut, fault_out
from .work_orders import WorkOrderOut, _wo_out

router = APIRouter(tags=["search"])

# the palette's caps (apps/web/features/search/load.ts)
CAP_PLANTS, CAP_LINES, CAP_MACHINES, CAP_DEEP = 50, 200, 400, 40
PAGE = 500


class MachineFaults(BaseModel):
    machine_id: str
    items: list[FaultCodeOut]


class MachineAlarms(BaseModel):
    machine_id: str
    items: list[AlarmRowOut]


class SearchIndexOut(BaseModel):
    plants: list[PlantOut]
    lines: list[LineOut]
    machines: list[MachineOut]
    devices: list[StoredDeviceOut]          # of the first 40 machines, as are the three below
    faults: list[MachineFaults]
    alarms: list[MachineAlarms]
    work_orders: list[WorkOrderOut]         # open ones only


def _take(fetch, cap: int) -> list:
    """Follow a store list's cursor until it ends or ``cap`` rows are held."""
    out, cursor = [], None
    while len(out) < cap:
        page = fetch(cursor)
        out += page.items
        cursor = page.next_cursor
        if not cursor:
            break
    return out[:cap]


@router.get("/search/index", response_model=SearchIndexOut)
def search_index(principal=Depends(require("plant:read"))) -> SearchIndexOut:
    import store
    from store import fault_codes, search_index as bulk

    with tenant_db(principal) as s:
        plants = _take(lambda c: store.plants.list(s, cursor=c, limit=PAGE), CAP_PLANTS)
        lines: list = []
        for p in plants:
            if len(lines) >= CAP_LINES:
                break
            lines += _take(lambda c: store.lines.list(s, p.id, cursor=c, limit=PAGE), CAP_LINES - len(lines))
        machines: list = []
        for line in lines:
            if len(machines) >= CAP_MACHINES:
                break
            machines += _take(lambda c: store.machines.list(s, line.id, cursor=c, limit=PAGE),
                              CAP_MACHINES - len(machines))
        deep = [m.id for m in machines[:CAP_DEEP]]
        devices = bulk.devices_for_machines(s, deep)
        faults = [(m, fault_codes.list_for_machine(s, m)) for m in deep]
        alarms = bulk.alarms_for_machines(s, deep)
        orders = bulk.open_orders_for_machines(s, deep)
    return SearchIndexOut(
        plants=[plant_out(p) for p in plants], lines=[line_out(x) for x in lines],
        machines=[machine_out(m) for m in machines], devices=[device_out(d) for d in devices],
        faults=[MachineFaults(machine_id=str(m), items=[fault_out(f, m) for f in got]) for m, got in faults if got],
        alarms=[MachineAlarms(machine_id=str(m), items=[_row_out(r) for r in got]) for m, got in alarms.items()],
        work_orders=[_wo_out(w) for w in orders])


@router.get("/plants/{plant_id}/devices", response_model=DevicePage)
def list_plant_devices(plant_id: UUID, cursor: Optional[str] = None, limit: int = Query(PAGE, ge=1, le=PAGE),
                       principal=Depends(require("plant:read"))) -> DevicePage:
    from store import search_index as bulk

    with tenant_db(principal) as s:
        page = bulk.plant_devices(s, plant_id, cursor=cursor, limit=limit)
        return DevicePage(items=[device_out(d) for d in page.items], next_cursor=page.next_cursor)
