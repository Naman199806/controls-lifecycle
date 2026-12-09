"""Persistent machines, their devices and spare coverage (api-contract-v3)."""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from parser import match_installed_base

from ..db import tenant_db
from ..deps import require
from ..schemas import MatchOut, MatchResponse
from ..schemas.machines import (
    DevicePage,
    MachineCreate,
    MachineOut,
    MachinePage,
    MachineUpdate,
    StoredDeviceOut,
    device_out,
    machine_out,
)

router = APIRouter(tags=["machines"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def _drain(fetch):
    """Collect every row of a paged store call."""
    out, cursor = [], None
    while True:
        page = fetch(cursor)
        out.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            return out


@router.post("/lines/{line_id}/machines", status_code=201, response_model=MachineOut)
def create_machine(line_id: UUID, body: MachineCreate, principal=Depends(require("plant:write"))) -> MachineOut:
    from store import lines, machines

    with tenant_db(principal) as s:
        lines.get(s, line_id)  # 404 for a missing or other-tenant line
        extra = {k: v for k, v in (("category", body.category), ("oem", body.oem), ("model", body.model)) if v}
        return machine_out(machines.create(
            s, line_id, body.name, criticality=body.criticality,
            downtime_cost_per_hour=body.downtime_cost_per_hour, **extra,
        ))


@router.patch("/machines/{machine_id}", response_model=MachineOut)
def update_machine(machine_id: UUID, body: MachineUpdate, principal=Depends(require("plant:write"))) -> MachineOut:
    """Change a machine's name, criticality, downtime cost, category, oem or model (only the fields sent)."""
    from store import machines

    try:
        changes = body.changes()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with tenant_db(principal) as s:
        return machine_out(machines.update(s, machine_id, **changes))


@router.get("/lines/{line_id}/machines", response_model=MachinePage)
def list_machines(
    line_id: UUID,
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("plant:read")),
) -> MachinePage:
    from store import lines, machines

    with tenant_db(principal) as s:
        lines.get(s, line_id)
        page = machines.list(s, line_id=line_id, cursor=cursor, limit=limit)
        return MachinePage(items=[machine_out(m) for m in page.items], next_cursor=page.next_cursor)


@router.get("/machines/{machine_id}", response_model=MachineOut)
def get_machine(machine_id: UUID, principal=Depends(require("plant:read"))) -> MachineOut:
    from store import machines

    with tenant_db(principal) as s:
        return machine_out(machines.get(s, machine_id))


@router.get("/machines/{machine_id}/devices", response_model=DevicePage)
def list_devices(
    machine_id: UUID,
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("plant:read")),
) -> DevicePage:
    from store import devices, machines

    with tenant_db(principal) as s:
        machines.get(s, machine_id)
        page = devices.list_by_machine(s, machine_id, cursor=cursor, limit=limit)
        return DevicePage(items=[device_out(d) for d in page.items], next_cursor=page.next_cursor)


@router.get("/devices/{device_id}", response_model=StoredDeviceOut)
def get_device(device_id: UUID, principal=Depends(require("plant:read"))) -> StoredDeviceOut:
    from store import devices

    with tenant_db(principal) as s:
        return device_out(devices.get(s, device_id))


@router.get("/machines/{machine_id}/coverage", response_model=MatchResponse)
def machine_coverage(
    machine_id: UUID,
    storeroom_id: Optional[list[UUID]] = Query(default=None),
    principal=Depends(require("inventory:write")),
) -> MatchResponse:
    """Match a machine's installed devices against storerooms of the same plant.

    Name storerooms with ``storeroom_id`` to narrow it; without it every storeroom of the plant counts.
    A plant with no storeroom yet returns no matches (nothing was checked), never an error.
    """
    from store import devices, lines, machines, storeroom
    from store import StoreNotFound

    with tenant_db(principal) as s:
        machine = machines.get(s, machine_id)
        plant_id = str(lines.get(s, machine.line_id).plant_id)
        items = []
        if storeroom_id:
            ids = list(storeroom_id)
        else:
            ids = [r.id for r in _drain(lambda c: storeroom.list_for_plant(s, UUID(plant_id), cursor=c,
                                                                           limit=MAX_LIMIT))]
        if not ids:
            return MatchResponse(matches=[])
        for sid in ids:
            room = storeroom.get(s, sid)
            if str(room.plant_id) != plant_id:
                raise StoreNotFound(f"storeroom {sid} not found in this machine's plant")
            items += [r.item for r in _drain(lambda c, sid=sid: storeroom.list(s, sid, cursor=c, limit=MAX_LIMIT))]
        devs = [d.device for d in _drain(lambda c: devices.list_by_machine(s, machine_id, cursor=c, limit=MAX_LIMIT))]
        matches = match_installed_base(devs, items)
    return MatchResponse(matches=[MatchOut(**m.to_dict()) for m in matches])
