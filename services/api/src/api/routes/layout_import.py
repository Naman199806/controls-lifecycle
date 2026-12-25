"""Import a plant's CAD floor plan (brief 308). The line map starts from the plant's drawing, not from drawn boxes.

POST /lines/{id}/layout-import/preview   read a DXF (or a PNG/JPEG/PDF background with two-point calibration) and
                                         propose footprints, names and machine matches. Writes nothing.
POST /lines/{id}/layout-import/confirm   the items a person ticked, checked against the line, as a layout draft in
                                         brief 307's draft body. Writes nothing: saving it is 307's job.

Fixed rules only (``parser.cad_plan``), no AI. Files are read in memory with size and entity limits; no external
reference is followed. Drawings above ``INLINE_MAX_BYTES`` go to the worker (202 + job) when the job kind is
registered. Read-only toward plant systems.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Literal, Optional
from uuid import UUID

import jobqueue.client
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from parser.cad_plan import MAX_BYTES, CadPlanError, CadPlanTooLarge, preview_plan, to_draft
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require
from .jobs import JobAccepted, _accept, _store_document

router = APIRouter(tags=["layout-import"])

JOB_KIND = "import_layout"
INLINE_MAX_BYTES = 5 * 1024 * 1024
Units = Literal["mm", "cm", "m", "in", "ft"]
Kind = Literal["machine", "conveyor", "zone", "label", "wall", "item"]


class LayoutImportUnitsOut(BaseModel):
    name: Units
    source: Literal["drawing", "chosen", "assumed"]
    mm_per_unit: float


class LayoutImportLayerOut(BaseModel):
    name: str
    entities: int
    role: Literal["machine", "conveyor", "background"]


class LayoutImportItemOut(BaseModel):
    key: str
    kind: Kind
    layer: str
    block: Optional[str]
    name: str
    footprint_mm: list[list[float]] = Field(description="outline in mm, origin top-left, y down")
    path_mm: Optional[list[list[float]]]
    rotation_deg: float
    height_mm: float
    z_order: int
    suggested: bool = Field(description="ticked by default; a person still confirms")
    machine_id: Optional[str]
    machine_name: Optional[str]
    match: Optional[Literal["exact", "normalised", "fuzzy", "alias"]]
    score: float


class LayoutImportPreviewOut(BaseModel):
    line_id: UUID
    line: str
    source: Literal["dxf", "image", "pdf"]
    units: Optional[LayoutImportUnitsOut] = None
    needs: list[Literal["units", "calibration"]]
    width_mm: Optional[float]
    height_mm: Optional[float]
    size_units: Optional[list[float]] = Field(None, description="image pixels or PDF points")
    mm_per_unit: Optional[float] = None
    layers: list[LayoutImportLayerOut] = []
    items: list[LayoutImportItemOut]
    machines_unmatched: list[str] = []
    background_svg: Optional[str] = None
    warnings: list[str]


class LayoutImportItemIn(BaseModel):
    kind: Kind = "item"
    machine_id: Optional[UUID] = None
    label: str = Field("", max_length=120)
    footprint_mm: list[tuple[float, float]] = Field(max_length=64)
    height_mm: Optional[float] = Field(None, ge=0, le=100_000)
    rotation_deg: float = 0


class LayoutImportConfirmIn(BaseModel):
    width_mm: float = Field(gt=0, le=1e8)
    height_mm: float = Field(gt=0, le=1e8)
    items: list[LayoutImportItemIn] = Field(max_length=500)


class LayoutImportDraftItemOut(BaseModel):
    id: UUID
    kind: Kind
    machine_id: Optional[str]
    label: str
    footprint: list[list[float]]
    height_mm: float
    rotation_deg: float
    z: int
    part: Optional[Literal["column", "door", "aisle", "guard"]] = None


class LayoutImportDrawingOut(BaseModel):
    units: Literal["mm"]
    width_mm: float
    depth_mm: float
    items: list[LayoutImportDraftItemOut]


class LayoutImportDraftOut(BaseModel):
    line_id: UUID
    drawing: LayoutImportDrawingOut = Field(description="the body to save as a layout draft (brief 307)")


def _line(principal: Any, line_id: UUID) -> Any:
    from store import known_names, table_mappings

    with tenant_db(principal) as s:
        ctx = table_mappings.line_context(s, line_id)       # 404 for a line of another tenant
        return SimpleNamespace(**vars(ctx), known=known_names.aliases(s))


def _known_machines(ctx: Any, out: dict) -> None:
    """A drawing name a person already said is one of this line's machines is matched to it (brief 329)."""
    known = getattr(ctx, "known", None)
    if known is None:
        return
    names = dict(ctx.machines)
    for item in out["items"]:
        mid = known.machine(item["name"], str(ctx.line_id)) if not item["machine_id"] else None
        if mid in names and all(i["machine_id"] != mid for i in out["items"]):
            item.update(machine_id=mid, machine_name=names[mid], match="alias", score=1.0, suggested=True)
    matched = {i["machine_id"] for i in out["items"]}
    out["machines_unmatched"] = [name for mid, name in ctx.machines if mid not in matched]


def _calibration(values: tuple[Optional[float], ...]):
    if all(v is None for v in values):
        return None
    if any(v is None for v in values):
        raise HTTPException(422, "calibration needs both points (p1x, p1y, p2x, p2y) and distance_mm")
    p1x, p1y, p2x, p2y, distance = values
    return (p1x, p1y), (p2x, p2y), distance


@router.post("/lines/{line_id}/layout-import/preview", response_model=LayoutImportPreviewOut,
             responses={202: {"model": JobAccepted}})
def preview_layout(line_id: UUID, file: UploadFile = File(...), units: Optional[Units] = Form(None),
                   machine_layers: Optional[str] = Form(None, max_length=500,
                                                        description="comma separated, e.g. MACH,EQUIP"),
                   p1x: Optional[float] = Form(None), p1y: Optional[float] = Form(None),
                   p2x: Optional[float] = Form(None), p2y: Optional[float] = Form(None),
                   distance_mm: Optional[float] = Form(None),
                   principal=Depends(require("ingest:write"))):
    calibration = _calibration((p1x, p1y, p2x, p2y, distance_mm))
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"plans above {MAX_BYTES // (1024 * 1024)} MB are not read")
    filename = (file.filename or "upload")[:200]
    layers = machine_layers.split(",") if machine_layers else None
    ctx = _line(principal, line_id)
    if len(data) > INLINE_MAX_BYTES and filename.lower().endswith(".dxf"):
        if JOB_KIND not in jobqueue.client.KINDS:
            raise HTTPException(413, f"drawings above {INLINE_MAX_BYTES // (1024 * 1024)} MB need the background "
                                     "worker; export only the line's area")
        import anyio

        ref = _store_document(data, filename, principal.tenant_id)
        params = {"document_ref": ref, "filename": filename, "machines": [list(m) for m in ctx.machines],
                  "units": units, "machine_layers": layers}
        job = anyio.from_thread.run(_accept, JOB_KIND, params, None, principal.tenant_id)
        return JSONResponse(job.model_dump(), status_code=202)
    try:
        out = preview_plan(data, filename, ctx.machines, units=units, machine_layers=layers, calibration=calibration)
    except CadPlanTooLarge as exc:
        raise HTTPException(413, exc.message) from None
    except CadPlanError as exc:
        raise HTTPException(422, exc.message) from None
    _known_machines(ctx, out)
    return LayoutImportPreviewOut(line_id=ctx.line_id, line=ctx.line, **out)


@router.post("/lines/{line_id}/layout-import/confirm", response_model=LayoutImportDraftOut)
def confirm_layout(line_id: UUID, body: LayoutImportConfirmIn,
                   principal=Depends(require("ingest:write"))) -> LayoutImportDraftOut:
    ctx = _line(principal, line_id)
    known = {mid for mid, _ in ctx.machines}
    items = [i.model_dump(mode="json") for i in body.items]
    if any(i["machine_id"] and i["machine_id"] not in known for i in items):
        raise HTTPException(422, "an item names a machine that is not on this line")
    try:
        draft = to_draft(body.width_mm, body.height_mm, items)
    except CadPlanError as exc:
        raise HTTPException(422, exc.message) from None
    return LayoutImportDraftOut(line_id=ctx.line_id, drawing=draft.to_dict())
