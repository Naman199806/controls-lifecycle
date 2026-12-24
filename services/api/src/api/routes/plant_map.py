"""Plant map (brief 316): every line of a plant on the plant's own floor plan, coloured by state and OEE.

GET  /plants/{id}/map           the plan, each line's outline and drawing, its OEE, and the plants you can switch to
GET  /plants/{id}/map/live      what each line is doing now (small; polled)
POST /plants/{id}/map/preview   read the plant's DXF (308's reader) and propose which outline is which line. Writes nothing.
POST /plants/{id}/map/plan      the same drawing plus the outlines a person confirmed: saved as the plant's plan

OEE and its "not compared" marks are the portfolio's (301); the line drawings are the published layouts (307); the
colour rules are ``rules.plant_map``. Admins and the operations role (company users) see every plant; others see the
plants of their teams, and everybody sees the plant of a company that has only one. The background is made on the server
from the drawing; no markup sent by a client is stored. Read-only toward plant systems; no model decides anything.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from parser.cad_plan import CadPlanError, CadPlanTooLarge, preview_plan
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from rules import plant_map as rules

from .. import rollup_rules as R
from ..db import tenant_db
from ..deps import require
from . import portfolio as portfolio_routes
from . import rollup as rollup_routes
from .live import STALE_AFTER

router = APIRouter(tags=["plant-map"])

MAX_PLAN_BYTES = 5 * 1024 * 1024
MAX_CORNERS = 64
MAX_PLACES = 200
DEFAULT_LINE_LAYERS = "LINE"


class PlantMapPlant(BaseModel):
    id: str
    name: str


class PlantMapShape(BaseModel):
    kind: str
    footprint: list[list[float]]


class PlantMapDrawing(BaseModel):
    width_mm: float
    depth_mm: float
    shapes: list[PlantMapShape]


class PlantMapLine(BaseModel):
    line_id: str
    name: str
    sample: bool
    footprint: Optional[list[list[float]]] = Field(description="outline on the plant plan in mm; null: not placed")
    drawing: Optional[PlantMapDrawing] = Field(description="the line's published layout, machines and conveyors")
    oee: Optional[float] = Field(description="ratio 0..1 of the latest finished week")
    oee_band: str = Field(description="high | middle | low | none")
    marks: list[str] = Field(description="why this OEE is not compared like for like (portfolio rule)")


class PlantMapPlan(BaseModel):
    width_mm: float
    depth_mm: float
    background_svg: str
    source_name: str
    updated_at: datetime


class PlantMapOut(BaseModel):
    plant_id: str
    plant_name: str
    plants: list[PlantMapPlant] = Field(description="the plants you may open")
    week: Optional[str]
    plan: Optional[PlantMapPlan]
    lines: list[PlantMapLine]
    can_edit: bool
    state_rule: str
    oee_source: str


class PlantMapLineState(BaseModel):
    line_id: str
    state: str = Field(description="running | stopped | faulted | idle | unknown")
    machines: int
    reporting: int


class PlantMapLiveOut(BaseModel):
    as_of: datetime
    lines: list[PlantMapLineState]


class PlantMapProposal(BaseModel):
    key: str
    name: str
    footprint: list[list[float]]
    line_id: Optional[str]
    match: Optional[str]
    score: float


class PlantMapPreviewOut(BaseModel):
    width_mm: float
    depth_mm: float
    background_svg: str
    units: str
    units_source: str
    outlines: list[PlantMapProposal]
    lines_unmatched: list[str]
    warnings: list[str]


class PlantMapSavedOut(BaseModel):
    placed: int


class _Place(BaseModel):
    line_id: UUID
    footprint: list[tuple[float, float]] = Field(min_length=3, max_length=MAX_CORNERS)


_PLACES = TypeAdapter(list[_Place])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _visible(principal: Any, plant_id: UUID) -> tuple[str, list[tuple[str, str]]]:
    """(plant id, the (id, name) plants this person may open). 404 for another company's plant, 403 otherwise."""
    who = rollup_routes.SqlSource().access(principal)
    names = dict(who["plants"])
    pid = str(plant_id)
    if R.company_allowed(is_admin=who["is_admin"], is_operations=who["is_operations"]) or len(names) == 1:
        visible = list(names)
    else:
        visible = [p for p in names if p in who["team_plants"]]
    if pid not in visible:
        if names and pid not in names:
            raise HTTPException(404, "Plant not found")
        raise HTTPException(403, "You can see the maps of your own teams' plants. Ask a plant admin to add you to a "
                                 "team, or for the operations role to see every plant.")
    return pid, [(p, names[p]) for p in visible]


def _lines(s: Any, plant_id: UUID) -> list[tuple[str, str]]:
    from store import lines as line_repo

    got = line_repo.list(s, plant_id=plant_id, limit=MAX_PLACES).items
    return [(str(x.id), x.name) for x in got]


@router.get("/plants/{plant_id}/map", response_model=PlantMapOut)
def plant_map(plant_id: UUID, principal=Depends(require("plant:read"))) -> PlantMapOut:
    from store import plant_map as repo
    from store import portfolio as st

    pid, plants = _visible(principal, plant_id)
    now = _now()
    facts, _, week = portfolio_routes._source().lines(principal, [pid], now, st.WEEK_WINDOWS[0])
    _, compared = st.compare(facts, current_definition=portfolio_routes.definition_id(), now=now,
                             weeks=st.WEEK_WINDOWS[0])
    by_id = {x.base.line_id: x for x in compared}
    with tenant_db(principal) as s:
        lines = _lines(s, plant_id)
        plan = repo.get(s, plant_id)
        drawings = repo.line_drawings(s, [UUID(i) for i, _ in lines])
    out = []
    for line_id, name in sorted(lines, key=lambda x: (x[1], x[0])):
        fact, drawing = by_id.get(line_id), drawings.get(line_id)
        oee = fact.base.oee if fact else None
        out.append(PlantMapLine(
            line_id=line_id, name=name, sample=bool(fact and fact.base.sample),
            footprint=plan.places.get(line_id) if plan else None,
            drawing=None if drawing is None else PlantMapDrawing(
                width_mm=drawing.width_mm, depth_mm=drawing.depth_mm,
                shapes=[PlantMapShape(kind=x.kind, footprint=x.footprint) for x in drawing.shapes]),
            oee=oee, oee_band=rules.oee_band(oee), marks=[m.reason for m in fact.marks] if fact else []))
    return PlantMapOut(
        plant_id=pid, plant_name=dict(plants)[pid], plants=[PlantMapPlant(id=i, name=n) for i, n in plants], week=week,
        plan=None if plan is None else PlantMapPlan(
            width_mm=plan.width_mm, depth_mm=plan.depth_mm, background_svg=plan.background_svg,
            source_name=plan.source_name, updated_at=plan.updated_at),
        lines=out, can_edit=principal.has_scope("ingest:write"), state_rule=rules.STATE_RULE,
        oee_source=rules.OEE_SOURCE)


@router.get("/plants/{plant_id}/map/live", response_model=PlantMapLiveOut)
def plant_map_live(plant_id: UUID, principal=Depends(require("plant:read"))) -> PlantMapLiveOut:
    from store import live
    from store import plant_map as repo

    _visible(principal, plant_id)
    now = _now()
    with tenant_db(principal) as s:
        lines = _lines(s, plant_id)
        machines = repo.machines_by_line(s, [UUID(i) for i, _ in lines])
        states = live.machine_states(s, [m for ms in machines.values() for m in ms])
    out = []
    for line_id, _ in lines:
        mine = machines.get(line_id, [])
        fresh = []
        for m in mine:
            st = states.get(m)
            seen = max((x for x in (st.last_seen, st.since) if x), default=None) if st else None
            if st and seen and now - seen <= STALE_AFTER:
                fresh.append(st.state)
        out.append(PlantMapLineState(line_id=line_id, state=rules.line_state(fresh), machines=len(mine),
                                     reporting=len(fresh)))
    return PlantMapLiveOut(as_of=now, lines=out)


def _read(principal: Any, plant_id: UUID, file: UploadFile, units: Optional[str], layers: str
          ) -> tuple[str, dict[str, Any], list[tuple[str, str]]]:
    """The uploaded DXF through 308's reader, matched to the plant's lines. Nothing is written."""
    _visible(principal, plant_id)
    filename = (file.filename or "plan.dxf")[:200]
    if not filename.lower().endswith((".dxf", ".dwg")):
        raise HTTPException(422, "upload the plant's floor plan as a DXF drawing")
    data = file.file.read(MAX_PLAN_BYTES + 1)
    if len(data) > MAX_PLAN_BYTES:
        raise HTTPException(413, f"plant plans above {MAX_PLAN_BYTES // (1024 * 1024)} MB are not read; export the "
                                 "walls and line outlines only")
    with tenant_db(principal) as s:
        lines = _lines(s, plant_id)
    try:
        out = preview_plan(data, filename, lines, units=units or None,
                           machine_layers=[x for x in layers.split(",") if x.strip()] or [DEFAULT_LINE_LAYERS])
    except CadPlanTooLarge as exc:
        raise HTTPException(413, exc.message) from None
    except CadPlanError as exc:
        raise HTTPException(422, exc.message) from None
    return filename, out, lines


def _known_lines(principal, out: dict, lines) -> None:
    """An outline name a person already said is one of this plant's lines is matched to it (brief 329)."""
    from store import known_names

    with tenant_db(principal) as s:
        known = known_names.aliases(s)
    ids = [str(i) for i, _ in lines]
    for item in out["items"]:
        lid = known.line(item["name"], ids) if not item["machine_id"] else None
        if lid and all(str(i["machine_id"]) != lid for i in out["items"]):
            item.update(machine_id=lid, match="alias", score=1.0)


@router.post("/plants/{plant_id}/map/preview", response_model=PlantMapPreviewOut)
def preview_plant_plan(plant_id: UUID, file: UploadFile = File(...), units: Optional[str] = Form(None, max_length=8),
                       line_layers: str = Form(DEFAULT_LINE_LAYERS, max_length=500),
                       principal=Depends(require("ingest:write"))) -> PlantMapPreviewOut:
    _, out, lines = _read(principal, plant_id, file, units, line_layers)
    _known_lines(principal, out, lines)
    outlines = [PlantMapProposal(key=i["key"], name=i["name"], footprint=i["footprint_mm"], line_id=i["machine_id"],
                                 match=i["match"], score=i["score"])
                for i in out["items"] if i["kind"] != "conveyor"]
    placed = {o.line_id for o in outlines}
    warnings = [w for w in out["warnings"] if not w.startswith("no machine layer")]
    if not any(layer["role"] == "machine" for layer in out["layers"]):
        warnings.append(f"no line layer ({line_layers}) in this drawing: name the layer that holds the line outlines")
    return PlantMapPreviewOut(
        width_mm=out["width_mm"], depth_mm=out["height_mm"], background_svg=out["background_svg"],
        units=out["units"]["name"], units_source=out["units"]["source"], outlines=outlines,
        lines_unmatched=[name for i, name in lines if i not in placed], warnings=warnings)


@router.post("/plants/{plant_id}/map/plan", response_model=PlantMapSavedOut)
def save_plant_plan(plant_id: UUID, file: UploadFile = File(...), places: str = Form(..., max_length=500_000),
                    units: Optional[str] = Form(None, max_length=8),
                    line_layers: str = Form(DEFAULT_LINE_LAYERS, max_length=500),
                    principal=Depends(require("ingest:write"))) -> PlantMapSavedOut:
    from store import plant_map as repo

    try:
        chosen = _PLACES.validate_python(json.loads(places))
    except (ValueError, ValidationError):
        raise HTTPException(422, "places is a list of {line_id, footprint: [[x, y], ...]}") from None
    if len(chosen) > MAX_PLACES or len({p.line_id for p in chosen}) != len(chosen):
        raise HTTPException(422, "each line is placed once")
    filename, out, _ = _read(principal, plant_id, file, units, line_layers)
    width, depth = out["width_mm"], out["height_mm"]
    for p in chosen:
        if not all(-1 <= x <= width + 1 and -1 <= y <= depth + 1 for x, y in p.footprint):       # NaN fails too
            raise HTTPException(422, "a line outline is outside the drawing")
    with tenant_db(principal) as s:
        repo.save(s, plant_id, width_mm=width, depth_mm=depth, background_svg=out["background_svg"],
                  source_name=filename, places={p.line_id: [list(x) for x in p.footprint] for p in chosen})
    return PlantMapSavedOut(placed=len(chosen))


__all__ = ["router"]
