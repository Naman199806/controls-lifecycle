"""A map without a floor plan (brief 343): the draft layout a fixed rule makes from the machine order.

GET  /lines/{id}/draft-layout                     where the line stands: order, sizes with their source, "not to scale"
POST /lines/{id}/draft-layout                     draw the approved order as a normal draft version of the layout
POST /lines/{id}/draft-layout/confirm             a person says the sizes and places are right
POST /lines/{id}/draft-layout/replaced            a version now holds a real floor plan
GET  /plants/{id}/draft-layouts                   which lines of a plant are still drafts
POST /lines/{id}/layout-picture                   keep a photo or sketch to trace under the drawing
GET  /lines/{id}/layout-picture/{document_id}     that picture, as an SVG the drawing can lie on

The rule is ``rules.draft_layout``. Nothing is read from the picture. A draft is never used for distances, walking
routes or anything that needs scale. Read-only toward plant systems.
"""
from __future__ import annotations

import base64
import hashlib
import io
import re
import uuid
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from jobqueue import get_documents
from jobqueue.errors import DocumentNotFound
from parser.core import ImageRefused, clean_image, image_type
from pydantic import BaseModel, ConfigDict, Field
from rules import draft_layout as rule
from store import documents
from store import draft_layout as repo
from store import layout as layouts
from store.errors import StoreNotFound

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["draft-layout"])

MAX_PICTURE_BYTES = 5 * 1024 * 1024
PICTURE_NAME = "layout-picture.svg"
_PICTURE = re.compile(
    r'<svg xmlns="http://www\.w3\.org/2000/svg" viewBox="0 0 [1-9]\d* [1-9]\d*">'
    r'<image href="data:image/(png|jpeg);base64,[A-Za-z0-9+/]+=*" width="[1-9]\d*" height="[1-9]\d*"/></svg>')


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftOrderEntry(_Strict):
    machine_id: UUID
    place: Literal["next", "beside", "branch"] = "next"


class DraftOrderBody(_Strict):
    order: list[DraftOrderEntry] = Field(min_length=1, max_length=rule.MAX_DRAFT_MACHINES)


class DraftReplacedBody(_Strict):
    version: int = Field(ge=1)


class DraftMachineOut(BaseModel):
    machine_id: UUID
    name: str
    shape: str
    width_mm: int
    depth_mm: int
    height_mm: int
    source: str


class DraftStatusOut(BaseModel):
    line_id: UUID
    made: bool = Field(description="The draft rule made a drawing of this line.")
    has_drawing: bool
    can_draft: bool
    published_not_to_scale: bool = Field(description="The line's current layout is a draft: show it as not to scale.")
    newest_not_to_scale: bool = Field(description="The version the editor opens is a draft.")
    made_by_name: Optional[str]
    made_at: Optional[datetime]
    confirmed_by_name: Optional[str]
    confirmed_at: Optional[datetime]
    basis: str = Field(description="What the order comes from: approved, stations, links, numbers, names or list.")
    why: str
    order: list[DraftOrderEntry]
    machines: list[DraftMachineOut] = Field(description="Every machine of the line with its size and the size's source.")


class DraftCreatedOut(BaseModel):
    version: int


class DraftLinesOut(BaseModel):
    line_ids: list[UUID]


class LayoutPictureOut(BaseModel):
    document_id: UUID
    width_px: int
    height_px: int


class LayoutPictureSvgOut(BaseModel):
    svg: str


def _machines(s, line_id: UUID) -> list[rule.DraftMachine]:
    return [rule.DraftMachine(m.id, m.name, m.category, m.chosen_shape) for m in repo.machines(s, line_id)]


def _suggest(s, line_id: UUID, machines: list[rule.DraftMachine], now: repo.Status) -> rule.Suggestion:
    links: list = []
    if now.newest is not None:
        d = layouts.get(s, line_id, now.newest).drawing
        links = rule.machine_links(d.items, d.links)
    return rule.suggest_order(machines, stations=repo.station_order(s, line_id), links=links)


def _status(s, line_id: UUID, detail: bool = True) -> DraftStatusOut:
    now = repo.status(s, line_id)
    machines = _machines(s, line_id) if detail else []
    state = now.state
    if not detail:
        order, basis, why = [], "", ""
    elif state is None:
        suggestion = _suggest(s, line_id, machines, now)
        order = [DraftOrderEntry(machine_id=e.machine_id, place=e.place) for e in suggestion.entries]
        basis, why = suggestion.basis, suggestion.why
    else:
        here = {m.id for m in machines}
        order = [e for e in (DraftOrderEntry(**x) for x in state.order) if e.machine_id in here]
        order += [DraftOrderEntry(machine_id=m.id) for m in machines if m.id not in {e.machine_id for e in order}]
        if order:
            order[0] = order[0].model_copy(update={"place": "next"})
        basis, why = "approved", "The order used for the draft."
    sizes = {m.id: rule.size_for(m) for m in machines}
    return DraftStatusOut(
        line_id=line_id, made=state is not None, has_drawing=now.has_drawing, can_draft=now.can_draft,
        published_not_to_scale=now.published_not_to_scale, newest_not_to_scale=now.newest_not_to_scale,
        made_by_name=state and state.made_by_name, made_at=state and state.made_at,
        confirmed_by_name=state and state.confirmed_by_name, confirmed_at=state and state.confirmed_at,
        basis=basis, why=why, order=order,
        machines=[DraftMachineOut(machine_id=m.id, name=m.name, **vars(sizes[m.id])) for m in machines])


@router.get("/lines/{line_id}/draft-layout", response_model=DraftStatusOut)
def draft_status(line_id: UUID, principal=Depends(require("plant:read")),
                 detail: bool = Query(True, description="false: only whether it is to scale, with no order or sizes.")):
    with tenant_db(principal) as s:
        return _status(s, line_id, detail)


@router.post("/lines/{line_id}/draft-layout", status_code=201, response_model=DraftCreatedOut)
def make_draft(line_id: UUID, body: DraftOrderBody, principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        try:
            drawn = rule.draft_layout([rule.Entry(e.machine_id, e.place) for e in body.order], _machines(s, line_id))
        except rule.DraftInputError as exc:
            raise HTTPException(422, str(exc)) from None
        drawing = layouts.Drawing(
            width_mm=drawn.width_mm, depth_mm=drawn.depth_mm, note=drawn.note,
            # every size the rule drew is a guess until a person sets or confirms it (brief 352)
            items=[layouts.Item(**vars(i), **({"size_source": "guess", "size_note": drawn.sizes[i.machine_id].source[:200]}
                                              if i.kind == "machine" else {})) for i in drawn.items],
            links=[layouts.Link(**{**vars(x), "path": list(x.path), "belt": x.belt and layouts.Belt(**vars(x.belt))})
                   for x in drawn.links])
        sizes = [{**vars(size), "machine_id": str(m)} for m, size in drawn.sizes.items()]
        version = repo.create(s, line_id, drawing, order=[e.model_dump(mode="json") for e in body.order], sizes=sizes,
                              fallback_name=principal.email or principal.user_id)
    return DraftCreatedOut(version=version)


@router.post("/lines/{line_id}/draft-layout/confirm", response_model=DraftStatusOut)
def confirm_draft(line_id: UUID, principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        repo.confirm(s, line_id, fallback_name=principal.email or principal.user_id)
        return _status(s, line_id)


@router.post("/lines/{line_id}/draft-layout/replaced", response_model=DraftStatusOut)
def draft_replaced(line_id: UUID, body: DraftReplacedBody, principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        repo.replaced(s, line_id, body.version)
        return _status(s, line_id)


@router.get("/plants/{plant_id}/draft-layouts", response_model=DraftLinesOut)
def plant_drafts(plant_id: UUID, principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        return DraftLinesOut(line_ids=repo.lines_not_to_scale(s, plant_id))


def _picture_svg(data: bytes) -> tuple[str, int, int]:
    """The picture without hidden data, inside an SVG of its own pixel size. Only PNG and JPEG."""
    from PIL import Image

    if image_type(data) not in ("png", "jpeg"):
        raise HTTPException(422, "send a JPEG or PNG picture")
    try:
        data = clean_image(data)
    except ImageRefused as exc:
        raise HTTPException(422, str(exc)) from None
    with Image.open(io.BytesIO(data)) as img:
        width, height = img.size
    kind = image_type(data)
    href = f"data:image/{kind};base64,{base64.b64encode(data).decode()}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">'
            f'<image href="{href}" width="{width}" height="{height}"/></svg>'), width, height


@router.post("/lines/{line_id}/layout-picture", status_code=201, response_model=LayoutPictureOut)
def save_picture(line_id: UUID, file: UploadFile = File(...), principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        repo.status(s, line_id)                                      # 404 for a line of another company
    data = file.file.read(MAX_PICTURE_BYTES + 1)
    if len(data) > MAX_PICTURE_BYTES:
        raise HTTPException(413, "this picture is too large: send one under 5 MB")
    svg, width, height = _picture_svg(data)
    body = svg.encode()
    with tenant_db(principal) as s:
        doc = documents.create(s, "other", PICTURE_NAME, hashlib.sha256(body).hexdigest(), len(body),
                               f"{uuid.uuid4().hex}.svg")
        get_documents().put(doc.storage_ref, principal.tenant_id, body)
    return LayoutPictureOut(document_id=doc.id, width_px=width, height_px=height)


@router.get("/lines/{line_id}/layout-picture/{document_id}", response_model=LayoutPictureSvgOut)
def picture(line_id: UUID, document_id: UUID, principal=Depends(require("plant:read"))):
    """Only a picture some version of this line's drawing lies on, and only in exactly the form we wrote it."""
    with tenant_db(principal) as s:
        ref = layouts.background_ref(s, line_id, document_id)
    try:
        svg = get_documents().get(ref, principal.tenant_id).decode("ascii", errors="replace")
    except DocumentNotFound:
        raise StoreNotFound("that picture is no longer stored") from None
    if not _PICTURE.fullmatch(svg):
        raise StoreNotFound("the background of this layout is not a picture")
    return LayoutPictureSvgOut(svg=svg)
