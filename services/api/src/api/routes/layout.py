"""Line layout (brief 307): the line drawn to scale, shared by the 2D map, the 3D view, the editor and CAD import.

GET  /lines/{id}/layout                               the current (latest published) layout, in one call
PUT  /lines/{id}/layout/draft                         save the whole drawing as a new draft version
GET  /lines/{id}/layout/versions                      who saved and published what, newest first
GET  /lines/{id}/layout/versions/{v}                  one version with its items and links
POST /lines/{id}/layout/versions/{v}/publish          make a draft the current layout
POST /lines/{id}/layout/versions/{v}/restore          copy an old version into a new draft

Everything is in millimetres; footprint points are as drawn (rotation_deg is already applied). The checks are the fixed
rules in ``rules.layout_checks``: a broken drawing is never saved; bounds and machine overlap are returned as ``issues``
on a draft and stop a publish. Read-only toward plant systems.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from rules.layout_checks import LayoutIssue, MAX_CORNERS, MAX_ITEMS, MAX_LINKS, check_layout
from store import layout as repo
from store.errors import StoreInvalidInput

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["line-layout"])

Coord = tuple[float, float]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class LineLayoutItemBody(_Strict):
    id: UUID = Field(description="Chosen by the client; keep it across saves.")
    kind: Literal["machine", "conveyor", "zone", "label", "wall"]
    machine_id: Optional[UUID] = None
    label: str = Field("", max_length=120)
    footprint: list[Coord] = Field(min_length=3, max_length=MAX_CORNERS)
    height_mm: float = Field(0, ge=0, le=100000)
    rotation_deg: float = Field(0, ge=0, lt=360)
    z: int = Field(0, ge=-1000, le=1000)


class LineLayoutLinkBody(_Strict):
    id: UUID
    from_item: UUID
    to_item: UUID
    kind: Literal["product", "scrap", "utility"] = "product"
    buffer_units: Optional[int] = Field(None, ge=0, le=1000000)
    path: list[Coord] = Field(default_factory=list, max_length=200)


class LineLayoutBackgroundBody(_Strict):
    document_id: UUID
    x_mm: float = 0
    y_mm: float = 0
    rotation_deg: float = Field(0, ge=0, lt=360)
    mm_per_unit: float = Field(1, gt=0, description="Scale: millimetres per unit of the background document.")


class LineLayoutDrawingBody(_Strict):
    units: str = "mm"
    width_mm: float = Field(gt=0, le=10_000_000)
    depth_mm: float = Field(gt=0, le=10_000_000)
    origin_x_mm: float = 0
    origin_y_mm: float = 0
    rotation_deg: float = Field(0, ge=0, lt=360)
    background: Optional[LineLayoutBackgroundBody] = None
    note: str = Field("", max_length=300)
    items: list[LineLayoutItemBody] = Field(default_factory=list, max_length=MAX_ITEMS)
    links: list[LineLayoutLinkBody] = Field(default_factory=list, max_length=MAX_LINKS)


class LineLayoutItemOut(BaseModel):
    id: UUID
    kind: str
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    label: str
    footprint: list[Coord]
    height_mm: float
    rotation_deg: float
    z: int


class LineLayoutLinkOut(BaseModel):
    id: UUID
    from_item: UUID
    to_item: UUID
    kind: str
    buffer_units: Optional[int]
    path: list[Coord]


class LineLayoutBackgroundOut(BaseModel):
    document_id: UUID
    x_mm: float
    y_mm: float
    rotation_deg: float
    mm_per_unit: float


class LineLayoutVersionOut(BaseModel):
    version: int
    status: Literal["draft", "published"]
    current: bool
    note: str
    restored_from: Optional[int]
    created_by: Optional[UUID]
    created_at: datetime
    published_by: Optional[UUID]
    published_at: Optional[datetime]


class LineLayoutOut(LineLayoutVersionOut):
    units: str
    width_mm: float
    depth_mm: float
    origin_x_mm: float
    origin_y_mm: float
    rotation_deg: float
    background: Optional[LineLayoutBackgroundOut]
    items: list[LineLayoutItemOut]
    links: list[LineLayoutLinkOut]


class LineLayoutIssueOut(BaseModel):
    code: str
    message: str
    item_ids: list[str]
    source: str


class LineLayoutSavedOut(BaseModel):
    layout: LineLayoutOut
    issues: list[LineLayoutIssueOut] = Field(description="Must be fixed before this draft can be published.")


class LineLayoutCurrentOut(BaseModel):
    line_id: UUID
    layout: Optional[LineLayoutOut] = Field(description="null until a version is published.")


class LineLayoutVersionsOut(BaseModel):
    items: list[LineLayoutVersionOut]
    next_cursor: Optional[str]


def _layout_out(v: repo.Layout) -> LineLayoutOut:
    d = v.drawing
    return LineLayoutOut(**vars(v.info), units=d.units, width_mm=d.width_mm, depth_mm=d.depth_mm,
                     origin_x_mm=d.origin_x_mm, origin_y_mm=d.origin_y_mm, rotation_deg=d.rotation_deg,
                     background=LineLayoutBackgroundOut(**vars(d.background)) if d.background else None,
                     items=[LineLayoutItemOut(**vars(i)) for i in d.items], links=[LineLayoutLinkOut(**vars(x)) for x in d.links])


def _issues(d: repo.Drawing) -> list[LayoutIssue]:
    return check_layout(units=d.units, width_mm=d.width_mm, depth_mm=d.depth_mm, items=d.items, links=d.links)


def _saved(v: repo.Layout) -> LineLayoutSavedOut:
    return LineLayoutSavedOut(layout=_layout_out(v), issues=[LineLayoutIssueOut(code=i.code, message=i.message, item_ids=list(i.item_ids),
                                                            source=i.source) for i in _issues(v.drawing)])


def _refuse(found: list[LayoutIssue], doing: str) -> None:
    if found:
        more = f" (and {len(found) - 5} more)" if len(found) > 5 else ""
        raise StoreInvalidInput(f"The layout cannot be {doing}: " + "; ".join(i.message for i in found[:5]) + more,
                                details={"codes": sorted({i.code for i in found})})


def _drawing(body: LineLayoutDrawingBody) -> repo.Drawing:
    return repo.Drawing(
        width_mm=body.width_mm, depth_mm=body.depth_mm, units=body.units, origin_x_mm=body.origin_x_mm,
        origin_y_mm=body.origin_y_mm, rotation_deg=body.rotation_deg, note=body.note,
        background=repo.Background(**body.background.model_dump()) if body.background else None,
        items=[repo.Item(**{**i.model_dump(), "footprint": [list(p) for p in i.footprint]}) for i in body.items],
        links=[repo.Link(**{**x.model_dump(), "path": [list(p) for p in x.path]}) for x in body.links])


@router.get("/lines/{line_id}/layout", response_model=LineLayoutCurrentOut)
def current_layout(line_id: UUID, principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        v = repo.current(s, line_id)
    return LineLayoutCurrentOut(line_id=line_id, layout=_layout_out(v) if v else None)


@router.put("/lines/{line_id}/layout/draft", response_model=LineLayoutSavedOut)
def save_draft(line_id: UUID, body: LineLayoutDrawingBody, principal=Depends(require("plant:write"))):
    drawing = _drawing(body)
    _refuse([i for i in _issues(drawing) if i.blocks_save], "saved")
    with tenant_db(principal) as s:
        return _saved(repo.save_draft(s, line_id, drawing))


@router.get("/lines/{line_id}/layout/versions", response_model=LineLayoutVersionsOut)
def versions(line_id: UUID, cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
             principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        page = repo.list_versions(s, line_id, cursor=cursor, limit=limit)
    return LineLayoutVersionsOut(items=[LineLayoutVersionOut(**vars(v)) for v in page.items], next_cursor=page.next_cursor)


@router.get("/lines/{line_id}/layout/versions/{version}", response_model=LineLayoutSavedOut)
def one_version(line_id: UUID, version: int, principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        return _saved(repo.get(s, line_id, version))


@router.post("/lines/{line_id}/layout/versions/{version}/publish", response_model=LineLayoutOut)
def publish(line_id: UUID, version: int, principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        _refuse(_issues(repo.get(s, line_id, version).drawing), "published")
        return _layout_out(repo.publish(s, line_id, version))


@router.post("/lines/{line_id}/layout/versions/{version}/restore", response_model=LineLayoutSavedOut)
def restore(line_id: UUID, version: int, principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        return _saved(repo.restore(s, line_id, version))
