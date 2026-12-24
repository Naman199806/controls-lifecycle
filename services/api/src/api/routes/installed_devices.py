"""Installed base (brief 329): every device already read from the plant's files, with its machine and line.

GET /installed-devices   cursor-paged; tenant scoped (RLS). Read-only.
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["installed-devices"])


class InstalledDeviceOut(BaseModel):
    id: UUID
    name: str
    catalog_number: str
    vendor: str
    firmware: Optional[str]
    machine_id: UUID
    machine_name: str
    line_name: str


class InstalledDevicePage(BaseModel):
    items: list[InstalledDeviceOut]
    next_cursor: Optional[str]


@router.get("/installed-devices", response_model=InstalledDevicePage)
def installed_devices(cursor: Optional[str] = Query(default=None, max_length=200),
                      limit: Optional[int] = Query(default=None, ge=1, le=200),
                      principal=Depends(require("plant:read"))) -> InstalledDevicePage:
    from store import devices

    with tenant_db(principal) as s:
        page = devices.list_installed(s, cursor, limit)
    return InstalledDevicePage(
        items=[InstalledDeviceOut(id=d.id, name=d.device.name, catalog_number=d.device.catalog_number,
                                  vendor=d.device.vendor, firmware=d.device.firmware, machine_id=d.machine_id,
                                  machine_name=machine, line_name=line)
               for d, machine, line in page.items],
        next_cursor=page.next_cursor)
