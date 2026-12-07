"""Persistent plants and lines (api-contract-v3). Every query runs in a tenant session (RLS)."""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from ..db import tenant_db
from ..deps import require
from ..schemas.plants import (
    LineCreate,
    LineOut,
    LinePage,
    PlantCreate,
    PlantOut,
    PlantPage,
    line_out,
    plant_out,
)

router = APIRouter(tags=["plants"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


@router.post("/plants", status_code=201, response_model=PlantOut)
def create_plant(body: PlantCreate, principal=Depends(require("plant:write"))) -> PlantOut:
    from store import plants

    with tenant_db(principal) as s:
        return plant_out(plants.create(s, body.name))


@router.get("/plants", response_model=PlantPage)
def list_plants(
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("plant:read")),
) -> PlantPage:
    from store import plants

    with tenant_db(principal) as s:
        page = plants.list(s, cursor=cursor, limit=limit)
        return PlantPage(items=[plant_out(p) for p in page.items], next_cursor=page.next_cursor)


@router.get("/plants/{plant_id}", response_model=PlantOut)
def get_plant(plant_id: UUID, principal=Depends(require("plant:read"))) -> PlantOut:
    from store import plants

    with tenant_db(principal) as s:
        return plant_out(plants.get(s, plant_id))


@router.post("/plants/{plant_id}/lines", status_code=201, response_model=LineOut)
def create_line(plant_id: UUID, body: LineCreate, principal=Depends(require("plant:write"))) -> LineOut:
    from store import lines, plants

    with tenant_db(principal) as s:
        plants.get(s, plant_id)  # 404 for a missing or other-tenant plant
        return line_out(lines.create(s, plant_id, body.name))


@router.get("/plants/{plant_id}/lines", response_model=LinePage)
def list_lines(
    plant_id: UUID,
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("plant:read")),
) -> LinePage:
    from store import lines, plants

    with tenant_db(principal) as s:
        plants.get(s, plant_id)
        page = lines.list(s, plant_id=plant_id, cursor=cursor, limit=limit)
        return LinePage(items=[line_out(x) for x in page.items], next_cursor=page.next_cursor)
