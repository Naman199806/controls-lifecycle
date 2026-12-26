"""Line layout (brief 307): the line drawn to scale, shared by the 2D map, the 3D view, the editor and CAD import.

GET  /lines/{id}/layout                               the current (latest published) layout, in one call
PUT  /lines/{id}/layout/draft                         save the whole drawing as a new draft version
PUT  /lines/{id}/layout/versions/{v}                  write over your own newest draft (autosave; 409 otherwise)
POST /lines/{id}/layout/background                    keep the drawing behind the layout: a DXF, or a finished job
GET  /lines/{id}/layout/background/{document_id}      that drawing as sanitised SVG
GET  /lines/{id}/layout/versions                      who saved and published what, newest first
GET  /lines/{id}/layout/versions/{v}                  one version with its items and links
POST /lines/{id}/layout/versions/{v}/publish          make a draft the current layout
POST /lines/{id}/layout/versions/{v}/restore          copy an old version into a new draft
PATCH /lines/{id}/layout/versions/{v}                 name a version and say why (brief 353)
POST /lines/{id}/layout/versions/{v}/review-request   send a draft to someone who may publish it (brief 353)
GET  /lines/{id}/layout/review                        the request still waiting, or the one sent back
POST /lines/{id}/layout/review/{rid}/send-back        answer a request without publishing
GET  /lines/{id}/areas                                the named areas the line owner approved (brief 340)
PUT  /lines/{id}/areas                                approve areas; an empty list goes back to the suggestion

Everything is in millimetres; footprint points are as drawn (rotation_deg is already applied). The checks are the fixed
rules in ``rules.layout_checks``: a broken drawing is never saved; bounds and machine overlap are returned as ``issues``
on a draft and stop a publish. Read-only toward plant systems.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import UUID
from xml.etree import ElementTree as ET     # to write SVG only; stored bytes are parsed with defusedxml

from defusedxml import ElementTree as SafeET
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from jobqueue import get_documents, get_status
from jobqueue.errors import DocumentNotFound
from parser.cad_plan import CadPlanError, CadPlanTooLarge, preview_plan
from pydantic import BaseModel, ConfigDict, Field
from rules import review_routing as rr
from rules.layout_checks import LayoutIssue, MAX_CORNERS, MAX_ITEMS, MAX_LINKS, check_layout
from store import documents
from store import line_hub, notification_events
from store import layout as repo
from store.errors import StoreInvalidInput, StoreNotFound

from ..db import tenant_db
from ..deps import require
from .layout_import import INLINE_MAX_BYTES, JOB_KIND

router = APIRouter(tags=["line-layout"])

Coord = tuple[float, float]
Part = Literal["column", "door", "aisle", "guard", "workplace", "cabinet", "storage"]
SizeSource = Literal["model", "data_sheet", "same_model", "guess", "set", "confirmed"]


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
    part: Optional[Part] = Field(None, description="What a wall or zone item is on the floor.")
    size_source: Optional[SizeSource] = Field(None, description="Where a machine's size came from; guess until a person says.")
    size_note: str = Field("", max_length=200)
    clear_mm: float = Field(0, ge=0, le=20000, description="Clear space round a machine for service; 0 is off.")
    locked: bool = Field(False, description="Stays put in the editor until a person unlocks it.")


class LineLayoutBeltBody(_Strict):
    item_id: UUID = Field(description="The conveyor item that draws this link's belt.")
    width_mm: float = Field(500, ge=100, le=5000)
    corners: list[Coord] = Field(default_factory=list, max_length=30,
                                 description="Corners a person dragged: the belt keeps going through them.")


class LineLayoutLinkBody(_Strict):
    id: UUID
    from_item: UUID
    to_item: UUID
    kind: Literal["product", "scrap", "utility"] = "product"
    buffer_units: Optional[int] = Field(None, ge=0, le=1000000)
    path: list[Coord] = Field(default_factory=list, max_length=200)
    belt: Optional[LineLayoutBeltBody] = None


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
    part: Optional[str] = None
    size_source: Optional[str] = None
    size_note: Optional[str] = None
    clear_mm: Optional[float] = None
    locked: bool


class LineLayoutBeltOut(BaseModel):
    item_id: UUID
    width_mm: float
    corners: list[Coord]


class LineLayoutLinkOut(BaseModel):
    id: UUID
    from_item: UUID
    to_item: UUID
    kind: str
    buffer_units: Optional[int]
    path: list[Coord]
    belt: Optional[LineLayoutBeltOut] = None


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
    revision: int = Field(description="Saves made to this version; send it back as base_revision.")
    created_by_name: Optional[str] = Field(None, description="Who saved it last, when the company knows the name.")
    name: Optional[str] = Field(None, description="What a person calls this version.")
    version_note: Optional[str] = None
    published_by_name: Optional[str] = None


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
                     items=[LineLayoutItemOut(**vars(i)) for i in d.items], links=[_link_out(x) for x in d.links])


def _link_out(x: repo.Link) -> LineLayoutLinkOut:
    return LineLayoutLinkOut(**{**vars(x), "belt": x.belt and vars(x.belt)})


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


def _item(body: LineLayoutItemBody) -> repo.Item:
    """A part belongs to a wall or a zone, a size's source and a clear space to a machine: a box changed from one to the
    other keeps neither."""
    got = {**body.model_dump(), "footprint": [list(p) for p in body.footprint]}
    if body.kind not in ("wall", "zone"):
        got["part"] = None
    if body.kind != "machine":
        got.update(size_source=None, size_note="", clear_mm=0)
    return repo.Item(**got)


def _link(body: LineLayoutLinkBody) -> repo.Link:
    belt = body.belt and repo.Belt(body.belt.item_id, body.belt.width_mm, [list(p) for p in body.belt.corners])
    return repo.Link(**{**body.model_dump(), "path": [list(p) for p in body.path], "belt": belt})


def _drawing(body: LineLayoutDrawingBody) -> repo.Drawing:
    return repo.Drawing(
        width_mm=body.width_mm, depth_mm=body.depth_mm, units=body.units, origin_x_mm=body.origin_x_mm,
        origin_y_mm=body.origin_y_mm, rotation_deg=body.rotation_deg, note=body.note,
        background=repo.Background(**body.background.model_dump()) if body.background else None,
        items=[_item(i) for i in body.items],
        links=[_link(x) for x in body.links])


@router.get("/lines/{line_id}/layout", response_model=LineLayoutCurrentOut)
def current_layout(line_id: UUID, principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        v = repo.current(s, line_id)
    return LineLayoutCurrentOut(line_id=line_id, layout=_layout_out(v) if v else None)


@router.put("/lines/{line_id}/layout/draft", response_model=LineLayoutSavedOut)
def save_draft(line_id: UUID, body: LineLayoutDrawingBody, principal=Depends(require("plant:write")),
               base_version: Optional[int] = Query(None, ge=0, description="Newest version you saw, 0 for none."),
               base_revision: Optional[int] = Query(None, ge=0, description="Its revision, 0 for none.")):
    if (base_version is None) != (base_revision is None):
        raise HTTPException(422, "send base_version and base_revision together")
    seen = None if base_version is None else (base_version, base_revision)
    drawing = _drawing(body)
    _refuse([i for i in _issues(drawing) if i.blocks_save], "saved")
    with tenant_db(principal) as s:
        return _saved(repo.save_draft(s, line_id, drawing, seen=seen))


@router.put("/lines/{line_id}/layout/versions/{version}", response_model=LineLayoutSavedOut)
def update_draft(line_id: UUID, version: int, body: LineLayoutDrawingBody, principal=Depends(require("plant:write")),
                 base_revision: Optional[int] = Query(None, ge=1, description="The revision you are writing over.")):
    drawing = _drawing(body)
    _refuse([i for i in _issues(drawing) if i.blocks_save], "saved")
    with tenant_db(principal) as s:
        return _saved(repo.update_draft(s, line_id, version, drawing, revision=base_revision))


# ---- the drawing behind the layout (brief 317) ----------------------------------------------------------------

_SVG_NS = "http://www.w3.org/2000/svg"
_STYLE = ("path{vector-effect:non-scaling-stroke}.wall{stroke-width:2px}"
          "text{fill:currentColor;stroke:none;font-family:sans-serif}")
_NUMBER = re.compile(r"-?\d+(\.\d+)?")
_PATH = re.compile(r"[MLZ0-9. -]*")
_LINE_KINDS = ("wall", "column", "door", "aisle", "guard")     # what the import marks (parser.cad_plan.preview)
MAX_SVG_BYTES = 8 * 1024 * 1024


def safe_svg(data: bytes) -> str:
    """The stored drawing rebuilt from an allow list: line paths and text, with our own style. Nothing else survives,
    so no script, event handler, link or outside reference can reach a browser, whatever the stored file holds."""
    refused = StoreInvalidInput("the background of this layout is not a drawing that can be shown")
    if len(data) > MAX_SVG_BYTES:
        raise refused
    try:
        root = SafeET.fromstring(data, forbid_dtd=True)
    except Exception:  # noqa: BLE001 - not XML, or XML with entities
        raise refused from None
    box = (root.get("viewBox") or "").split()
    if root.tag != f"{{{_SVG_NS}}}svg" or len(box) != 4 or not all(_NUMBER.fullmatch(v) for v in box):
        raise refused
    out = ET.Element("svg", {"xmlns": _SVG_NS, "viewBox": " ".join(box), "fill": "none", "stroke": "currentColor"})
    ET.SubElement(out, "style").text = _STYLE
    for el in root.iter():
        if el.tag == f"{{{_SVG_NS}}}path" and _PATH.fullmatch(el.get("d") or ""):
            mark = {"class": el.get("class")} if el.get("class") in _LINE_KINDS else {}
            ET.SubElement(out, "path", {**mark, "d": el.get("d")})
        elif el.tag == f"{{{_SVG_NS}}}text":
            at = {k: el.get(k) for k in ("x", "y", "font-size") if _NUMBER.fullmatch(el.get(k) or "")}
            ET.SubElement(out, "text", at).text = el.text
    return ET.tostring(out, encoding="unicode")


class LineLayoutBackgroundSavedOut(BaseModel):
    document_id: UUID


class LineLayoutBackgroundSvgOut(BaseModel):
    svg: str


def _require_line(principal, line_id: UUID) -> None:
    with tenant_db(principal) as s:
        repo.list_versions(s, line_id, limit=1)         # 404 for a line of another company


def _store_background(principal, svg: str) -> UUID:
    data = svg.encode()
    with tenant_db(principal) as s:
        doc = documents.create(s, "other", "floor-plan-background.svg", hashlib.sha256(data).hexdigest(), len(data),
                               f"{uuid.uuid4().hex}.svg")
        get_documents().put(doc.storage_ref, principal.tenant_id, data)
    return doc.id


def _with_outlines(svg: str, items: list, keys: set[str]) -> str:
    """The reader leaves every proposed footprint out of the drawing behind (it becomes a layout item). The ones a
    person unticks become nothing, so their outlines go back into that drawing (brief 324)."""
    paths = "".join('<path d="M' + " ".join(f"{x:g} {y:g}" for x, y in i["footprint_mm"]) + 'Z"/>'
                    for i in items if i["key"] in keys)
    return svg.removesuffix("</svg>") + paths + "</svg>" if svg.endswith("</svg>") else svg


@router.post("/lines/{line_id}/layout/background", response_model=LineLayoutBackgroundSavedOut)
def save_background(line_id: UUID, file: Optional[UploadFile] = File(None),
                    job_id: Optional[str] = Form(None, max_length=64), units: Optional[str] = Form(None, max_length=8),
                    machine_layers: Optional[str] = Form(None, max_length=500),
                    unticked: Optional[str] = Form(None, max_length=8000,
                                                   description="comma separated item keys not put on the layout"),
                    principal=Depends(require("plant:write"))):
    """The drawing is read here (or by the import job), never taken as markup from the client."""
    _require_line(principal, line_id)
    if job_id:
        status = get_status(job_id, principal.tenant_id)
        if status is None or status.kind != JOB_KIND:
            raise HTTPException(404, "that drawing is no longer available; upload it again")
        if status.state != "succeeded":
            raise HTTPException(409, "the drawing is still being read")
        read = status.result or {}
    elif file is not None and (file.filename or "").lower().endswith(".dxf"):
        data = file.file.read(INLINE_MAX_BYTES + 1)
        if len(data) > INLINE_MAX_BYTES:
            raise HTTPException(413, "this drawing is large: send the job that read it instead of the file")
        try:
            read = preview_plan(data, file.filename, [], units=units or None,
                                machine_layers=machine_layers.split(",") if machine_layers else None)
        except CadPlanTooLarge as exc:
            raise HTTPException(413, exc.message) from None
        except CadPlanError as exc:
            raise HTTPException(422, exc.message) from None
    else:
        raise HTTPException(422, "send the DXF drawing, or the job that read it")
    svg = read.get("background_svg")
    if svg and unticked:
        svg = _with_outlines(svg, read.get("items") or [], set(unticked.split(",")))
    if not svg:
        raise HTTPException(422, "that drawing has nothing to show behind the layout")
    return LineLayoutBackgroundSavedOut(document_id=_store_background(principal, svg))


@router.get("/lines/{line_id}/layout/background/{document_id}", response_model=LineLayoutBackgroundSvgOut)
def background(line_id: UUID, document_id: UUID, principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        ref = repo.background_ref(s, line_id, document_id)
    try:
        data = get_documents().get(ref, principal.tenant_id)
    except DocumentNotFound:
        raise StoreNotFound("the background drawing is no longer stored; import the floor plan again") from None
    return LineLayoutBackgroundSvgOut(svg=safe_svg(data))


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


# ---- areas of a line (brief 340) ------------------------------------------------------------------------------

class LineAreaBody(_Strict):
    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=60)
    machine_ids: list[UUID] = Field(min_length=1, max_length=MAX_ITEMS)


class LineAreasBody(_Strict):
    areas: list[LineAreaBody] = Field(max_length=50)


class LineAreasOut(BaseModel):
    line_id: UUID
    areas: list[LineAreaBody] = Field(description="Empty until a person approves some.")
    approved_by_name: Optional[str]
    approved_at: Optional[datetime]


def _areas_out(line_id: UUID, a: repo.Areas) -> LineAreasOut:
    return LineAreasOut(line_id=line_id, areas=a.areas, approved_by_name=a.approved_by_name, approved_at=a.approved_at)


@router.get("/lines/{line_id}/areas", response_model=LineAreasOut)
def line_areas(line_id: UUID, principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        return _areas_out(line_id, repo.areas(s, line_id))


@router.put("/lines/{line_id}/areas", response_model=LineAreasOut)
def approve_areas(line_id: UUID, body: LineAreasBody, principal=Depends(require("plant:write"))):
    if any(not a.name.strip() for a in body.areas):
        raise HTTPException(422, "every area needs a name")
    wanted = [{"id": a.id, "name": a.name.strip(), "machine_ids": [str(m) for m in a.machine_ids]} for a in body.areas]
    with tenant_db(principal) as s:
        return _areas_out(line_id, repo.save_areas(s, line_id, wanted))


# ---- names, and sending to someone who may publish (brief 353) -------------------------------------------------

class LineLayoutNameBody(_Strict):
    name: str = Field("", max_length=60)
    version_note: str = Field("", max_length=300)


class LineLayoutReviewRequestBody(_Strict):
    note: str = Field("", max_length=300, description="What the person asking wants the reader to know.")


class LineLayoutSendBackBody(_Strict):
    reply: str = Field(min_length=1, max_length=300)


class LineLayoutReviewOut(BaseModel):
    id: UUID
    version: int
    revision: int = Field(description="The draft's saves when it was sent; a later one was changed since.")
    status: Literal["open", "sent_back", "published", "replaced"]
    note: str
    reply: str
    routed_to: list[UUID]
    routed_to_names: list[str]
    requested_by: Optional[UUID]
    requested_by_name: Optional[str]
    requested_at: datetime
    decided_by: Optional[UUID]
    decided_by_name: Optional[str]
    decided_at: Optional[datetime]


class LineLayoutReviewCurrentOut(BaseModel):
    review: Optional[LineLayoutReviewOut]


def _review_out(r: repo.Review) -> LineLayoutReviewOut:
    return LineLayoutReviewOut(**vars(r))


@router.patch("/lines/{line_id}/layout/versions/{version}", response_model=LineLayoutVersionOut)
def name_version(line_id: UUID, version: int, body: LineLayoutNameBody, principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        return LineLayoutVersionOut(**vars(repo.set_name(s, line_id, version, body.name, body.version_note)))


@router.get("/lines/{line_id}/layout/review", response_model=LineLayoutReviewCurrentOut)
def pending_review(line_id: UUID, principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        r = repo.pending_review(s, line_id)
    return LineLayoutReviewCurrentOut(review=_review_out(r) if r else None)


@router.post("/lines/{line_id}/layout/versions/{version}/review-request", response_model=LineLayoutReviewOut)
def request_review(line_id: UUID, version: int, body: LineLayoutReviewRequestBody,
                   principal=Depends(require("plant:write"))):
    """Routed like a change to line main (``rules.review_routing``): the line's owner, or whoever covers. Anyone who may
    publish can still open and publish it. A draft that could not be published is not sent."""
    with tenant_db(principal) as s:
        saved = repo.get(s, line_id, version)
        _refuse(_issues(saved.drawing), "sent")
        stewards = [rr.Steward(user_id=str(x.user_id), role=x.role, display_name=x.display_name, away_from=x.away_from,
                               away_until=x.away_until, safety_reviewer=x.safety_reviewer)
                    for x in line_hub.list_stewards(s, line_id)]
        routed = rr.route_review(stewards, author_id=str(s.user_id), safety=False,
                                 today=datetime.now(timezone.utc).date())
        r = repo.request_review(s, line_id, version, body.note, [UUID(u) for u in routed.approvers])
        notification_events.emit(s, notification_events.EventIn(
            event_type="signoff_requested", title=f"Layout version {version} is waiting to be published",
            dedupe_key=f"layout-review:{r.id}", link=f"/lines/{line_id}/layout-editor", ref_kind="other", ref_id=r.id,
            assigned_to=r.routed_to))
    return _review_out(r)


@router.post("/lines/{line_id}/layout/review/{review_id}/send-back", response_model=LineLayoutReviewOut)
def send_back(line_id: UUID, review_id: UUID, body: LineLayoutSendBackBody, principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        r = repo.send_back(s, line_id, review_id, body.reply)
        if r.requested_by:
            notification_events.emit(s, notification_events.EventIn(
                event_type="signoff_requested", title=f"Layout version {r.version} was sent back",
                dedupe_key=f"layout-back:{r.id}", link=f"/lines/{line_id}/layout-editor", ref_kind="other", ref_id=r.id,
                assigned_to=[r.requested_by]))
    return _review_out(r)
