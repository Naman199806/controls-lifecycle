"""GET /plant-pc (brief 367): the signed-in plant's own PCs, one line each. The fleet page shows the same lines."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterator
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from store import collector_pc

from ..core.auth import Principal
from ..db import tenant_db
from ..deps import require
from ..plant_pc import PlantPcOut, view

router = APIRouter(tags=["plant-pc"])
_PEOPLE = require("plant:read")


class PlantPcList(BaseModel):
    tenant_id: UUID
    items: list[PlantPcOut]


def get_now() -> datetime:
    return datetime.now(timezone.utc)


def get_pc_rows(principal: Principal = Depends(_PEOPLE)) -> Iterator[list[Any]]:
    """Overridable in tests."""
    with tenant_db(principal) as s:
        yield collector_pc.list_rows(s)


@router.get("/plant-pc", response_model=PlantPcList)
def list_plant_pcs(principal: Principal = Depends(_PEOPLE), rows: list[Any] = Depends(get_pc_rows),
                   now: datetime = Depends(get_now)) -> PlantPcList:
    return PlantPcList(tenant_id=principal.tenant_id, items=[view(r, now) for r in rows])
