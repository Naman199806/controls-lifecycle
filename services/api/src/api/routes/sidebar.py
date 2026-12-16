"""Your sidebar (brief 221).

GET    /me/sidebar              my saved pins (null: the role default), plus my plant's role defaults and locks
PUT    /me/sidebar              save my pins, labels and headings (my own row only)
DELETE /me/sidebar              reset to my role's default
GET    /plants/{id}/sidebar     a plant's role defaults and locked pages
PUT    /plants/{id}/sidebar     owner/admin: set them (at most 3 locked)

A pin is UI shaping, not a permission, so your own changes need only plant:read (like your persona). Setting a plant's
defaults needs plant:write and the owner or admin tenant role (store.sidebar_prefs checks it; RLS in 0221 again).
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

import store.sidebar_prefs as sidebar
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["sidebar"])


class PinModel(BaseModel):
    key: str = Field(max_length=40)
    label: Optional[str] = Field(default=None, max_length=sidebar.MAX_LABEL)
    group: Optional[str] = Field(default=None, max_length=sidebar.MAX_LABEL)


class SidebarPrefs(BaseModel):
    pins: list[PinModel] = Field(max_length=sidebar.MAX_STORED)
    groups: list[str] = Field(default_factory=list, max_length=sidebar.MAX_GROUPS)


class PlantSidebarIn(BaseModel):
    defaults: dict[str, list[str]] = Field(default_factory=dict, description="role (line_owner, manager, maintenance, "
                                                                             "quality, controls) -> page keys")
    locked: list[str] = Field(default_factory=list, max_length=sidebar.MAX_LOCKS)


class PlantSidebarOut(BaseModel):
    plant_id: Optional[UUID]
    defaults: dict[str, list[str]]
    locked: list[str]


class MySidebarOut(PlantSidebarOut):
    prefs: Optional[SidebarPrefs] = Field(description="null: nothing saved, show the role default")


def _plant_out(p: sidebar.PlantSidebar) -> PlantSidebarOut:
    return PlantSidebarOut(plant_id=p.plant_id, defaults=p.defaults, locked=p.locked)


@router.get("/me/sidebar", response_model=MySidebarOut)
def my_sidebar(principal=Depends(require("plant:read"))) -> MySidebarOut:
    with tenant_db(principal) as s:
        prefs = sidebar.get_prefs(s)
        plant = sidebar.get_plant(s, sidebar.my_plant(s))
    return MySidebarOut(prefs=prefs, plant_id=plant.plant_id, defaults=plant.defaults, locked=plant.locked)


@router.put("/me/sidebar", response_model=SidebarPrefs)
def save_my_sidebar(body: SidebarPrefs, principal=Depends(require("plant:read"))) -> SidebarPrefs:
    with tenant_db(principal) as s:
        doc = sidebar.save_prefs(s, [p.model_dump(exclude_none=True) for p in body.pins], body.groups)
    return SidebarPrefs(**doc)


@router.delete("/me/sidebar", status_code=204)
def reset_my_sidebar(principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        sidebar.reset_prefs(s)
    return Response(status_code=204)


@router.get("/plants/{plant_id}/sidebar", response_model=PlantSidebarOut)
def plant_sidebar(plant_id: UUID, principal=Depends(require("plant:read"))) -> PlantSidebarOut:
    with tenant_db(principal) as s:
        return _plant_out(sidebar.get_plant(s, plant_id))


@router.put("/plants/{plant_id}/sidebar", response_model=PlantSidebarOut)
def set_plant_sidebar(plant_id: UUID, body: PlantSidebarIn, principal=Depends(require("plant:write"))) -> PlantSidebarOut:
    with tenant_db(principal) as s:
        return _plant_out(sidebar.set_plant(s, plant_id, body.defaults, body.locked))
