"""The line in 3D (brief 342): saved views, and parts a person put on a machine.

GET    /lines/{id}/views                 my saved views of the line and the line's named ones
POST   /lines/{id}/views                 save a view for myself (a name saved again replaces it)
DELETE /lines/{id}/views/{view}          remove one of mine
POST   /lines/{id}/named-views           name a view for the whole line
DELETE /lines/{id}/named-views/{view}    remove a named one
GET    /machines/{id}/part-places        where people put this machine's parts
PUT    /machines/{id}/part-places        a tap: put (or move) a part here, saved with who and when
DELETE /machines/{id}/part-places        take a part off the picture; it stays in the list

Places follow the machine card's role trimming (brief 309): a role that gets no spare parts section gets no places and
can place none. A place says only where a person tapped. It is never a verdict on a part. Read-only toward plant systems.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from parser.core import normalize_catalog_number
from pydantic import BaseModel, ConfigDict, Field
from store import line_3d as repo

from ..db import tenant_db
from ..deps import require
from .machine_summary import SECTIONS, card_role

router = APIRouter(tags=["line 3D"])


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


Metres = float
Point = tuple[Metres, Metres, Metres]


class SavedViewIn(_Strict):
    name: str = Field(min_length=1, max_length=60)
    view: Literal["orbit", "top", "walk"]
    position: Point
    target: Point
    your_name: str = Field("", max_length=120)


class SavedViewOut(BaseModel):
    id: UUID
    name: str
    scope: Literal["mine", "line"]
    view: Literal["orbit", "top", "walk"]
    position: list[float]
    target: list[float]
    mine: bool
    by: str


class SavedViewsOut(BaseModel):
    views: list[SavedViewOut]


class PartPlaceIn(_Strict):
    catalog_number: str = Field(min_length=1, max_length=80)
    x: float = Field(ge=-0.5, le=0.5, description="share of the machine's width, from its middle")
    y: float = Field(ge=0, le=1, description="share of the machine's height, from the floor")
    z: float = Field(ge=-0.5, le=0.5, description="share of the machine's depth, from its middle")
    your_name: str = Field(min_length=1, max_length=120)


class PartPlaceOut(BaseModel):
    catalog_number: str
    x: float
    y: float
    z: float
    placed_by: str
    placed_at: datetime


class PartPlacesOut(BaseModel):
    places: list[PartPlaceOut]
    can_place: bool


def _me(principal: Any) -> Optional[UUID]:
    """A person's id; a service key has none."""
    try:
        return UUID(str(principal.user_id))
    except ValueError:
        return None


def _out(v: Any, me: Optional[UUID]) -> SavedViewOut:
    return SavedViewOut(id=v.id, name=v.name, scope=v.scope, view=v.view, position=v.position, target=v.target,
                        mine=me is not None and v.user_id == me and v.scope == "mine", by=v.created_by_name)


@router.get("/lines/{line_id}/views", response_model=SavedViewsOut)
def saved_views(line_id: UUID, principal=Depends(require("plant:read"))) -> SavedViewsOut:
    me = _me(principal)
    with tenant_db(principal) as s:
        return SavedViewsOut(views=[_out(v, me) for v in repo.views(s, line_id, me)])


def _save(line_id: UUID, body: SavedViewIn, principal: Any, scope: str) -> SavedViewOut:
    me = _me(principal)
    if me is None and scope == "mine":
        raise HTTPException(422, "Only a signed-in person has views of their own")
    if any(abs(n) > 100_000 for n in (*body.position, *body.target)):
        raise HTTPException(422, "That camera is far outside any line")
    with tenant_db(principal) as s:
        v = repo.add_view(s, line_id, user_id=me, scope=scope, name=body.name, view=body.view,
                          position=body.position, target=body.target, by=body.your_name)
    return _out(v, me)


@router.post("/lines/{line_id}/views", response_model=SavedViewOut)
def save_my_view(line_id: UUID, body: SavedViewIn, principal=Depends(require("plant:read"))) -> SavedViewOut:
    return _save(line_id, body, principal, "mine")


@router.post("/lines/{line_id}/named-views", response_model=SavedViewOut)
def save_line_view(line_id: UUID, body: SavedViewIn, principal=Depends(require("plant:write"))) -> SavedViewOut:
    return _save(line_id, body, principal, "line")


def _drop(line_id: UUID, view_id: UUID, principal: Any, scope: str) -> Response:
    with tenant_db(principal) as s:
        repo.remove_view(s, line_id, view_id, scope=scope, user_id=_me(principal))
    return Response(status_code=204)


@router.delete("/lines/{line_id}/views/{view_id}", status_code=204)
def remove_my_view(line_id: UUID, view_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    return _drop(line_id, view_id, principal, "mine")


@router.delete("/lines/{line_id}/named-views/{view_id}", status_code=204)
def remove_line_view(line_id: UUID, view_id: UUID, principal=Depends(require("plant:write"))) -> Response:
    return _drop(line_id, view_id, principal, "line")


# ---- parts on a machine ------------------------------------------------------------------------------------------

def _role(s: Any, principal: Any, machine_id: UUID) -> str:
    """The machine card's role; a service key sees what an engineer sees."""
    return "engineer" if _me(principal) is None else card_role(s, principal, machine_id)


def _sees(s: Any, principal: Any, machine_id: UUID) -> bool:
    return "spares" in SECTIONS[_role(s, principal, machine_id)]


def _catalog(raw: str) -> str:
    base, series = normalize_catalog_number(raw)
    if not base:
        raise HTTPException(422, "Give the part's catalog number")
    return f"{base}/{series}" if series else base


def _places(s: Any, machine_id: UUID) -> PartPlacesOut:
    return PartPlacesOut(can_place=True, places=[
        PartPlaceOut(catalog_number=p.catalog_number, x=p.x, y=p.y, z=p.z, placed_by=p.placed_by_name, placed_at=p.placed_at)
        for p in repo.places(s, machine_id)])


@router.get("/machines/{machine_id}/part-places", response_model=PartPlacesOut)
def part_places(machine_id: UUID, principal=Depends(require("plant:read"))) -> PartPlacesOut:
    with tenant_db(principal) as s:
        if not _sees(s, principal, machine_id):
            return PartPlacesOut(places=[], can_place=False)
        return _places(s, machine_id)


def _must_see(s: Any, principal: Any, machine_id: UUID) -> None:
    if not _sees(s, principal, machine_id):
        raise HTTPException(403, "Your role does not see this machine's spare parts")


@router.put("/machines/{machine_id}/part-places", response_model=PartPlacesOut)
def place_part(machine_id: UUID, body: PartPlaceIn, principal=Depends(require("plant:write"))) -> PartPlacesOut:
    number = _catalog(body.catalog_number)
    with tenant_db(principal) as s:
        _must_see(s, principal, machine_id)
        repo.place(s, machine_id, catalog_number=number, x=body.x, y=body.y, z=body.z, user_id=_me(principal),
                   name=body.your_name)
        return _places(s, machine_id)


@router.delete("/machines/{machine_id}/part-places", response_model=PartPlacesOut)
def remove_part(machine_id: UUID, catalog_number: str = Query(min_length=1, max_length=80),
                principal=Depends(require("plant:write"))) -> PartPlacesOut:
    with tenant_db(principal) as s:
        _must_see(s, principal, machine_id)
        repo.remove_place(s, machine_id, _catalog(catalog_number))
        return _places(s, machine_id)
