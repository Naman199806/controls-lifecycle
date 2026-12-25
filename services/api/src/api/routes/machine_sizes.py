"""Machines with their real size (brief 352): what each machine of a line starts at when it is put on the floor.

GET  /lines/{id}/machine-sizes                     each machine's size, where it came from, and the flow order
POST /lines/{id}/machine-sizes/read-data-sheets    read the sizes the line's machine manuals state, a few at a time

The choice is ``rules.machine_sizes`` (3D model, data sheet, same model elsewhere, else a guess), the reading is
``parser.documents.read_size``. Fixed rules, no model; read-only toward plant systems.
"""
from __future__ import annotations

from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from jobqueue import get_documents
from jobqueue.errors import DocumentNotFound
from parser.documents import ManualPdfError, read_pdf, read_size
from pydantic import BaseModel, Field
from rules import draft_layout as order_rule
from rules import machine_sizes as rule
from store import draft_layout as drafts
from store import layout as layouts
from store import machine_sizes as repo

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["machine-sizes"])

#: data sheets are short; a longer manual is read this far
MAX_PAGES = 40


class MachineSizeOut(BaseModel):
    machine_id: UUID
    name: str
    model: str = Field(description="Maker and model as recorded; empty when unknown.")
    shape: str
    width_mm: int
    depth_mm: int
    height_mm: int
    source: Literal["model", "data_sheet", "same_model", "guess"]
    note: str
    clear_mm: Optional[int] = Field(None, description="Service clearance its data sheet states; off until a person uses it.")


class MachineSizesOut(BaseModel):
    machines: list[MachineSizeOut] = Field(description="Every machine of the line, in flow order.")
    unread_data_sheets: int = Field(description="Manuals not read for a size yet (at most 10 are counted).")


def _order(s, line_id: UUID, machines: list[repo.Machine]) -> list[UUID]:
    """Flow order by the draft rule (brief 343): stations, else links already drawn, else names."""
    links: list = []
    versions = layouts.list_versions(s, line_id, limit=1).items
    if versions:
        d = layouts.get(s, line_id, versions[0].version).drawing
        links = order_rule.machine_links(d.items, d.links)
    drawn = [order_rule.DraftMachine(m.id, m.name, m.category, m.chosen_shape) for m in machines]
    return [e.machine_id for e in order_rule.suggest_order(drawn, drafts.station_order(s, line_id), links).entries]


def _sizes(s, line_id: UUID) -> MachineSizesOut:
    machines = repo.machines(s, line_id)
    models, sheets = repo.models(s, line_id), repo.sheets(s, line_id)
    elsewhere = repo.placed_elsewhere(s, line_id, [m for m in machines if m.id not in models])
    out = {}
    for m in machines:
        model, sheet, other = models.get(m.id), sheets.get(m.id), elsewhere.get(m.id)
        got = rule.start_size(
            order_rule.DraftMachine(m.id, m.name, m.category, m.chosen_shape),
            model=rule.Model3D(tuple(model.size_mm), model.turn_deg, model.tip_x_deg, model.tip_z_deg) if model else None,
            sheet=rule.Sheet(**vars(sheet)) if sheet else None,
            sibling=rule.Sibling(**vars(other)) if other else None)
        out[m.id] = MachineSizeOut(machine_id=m.id, name=m.name, model=" ".join(x for x in (m.oem, m.model) if x),
                                   **vars(got))
    return MachineSizesOut(machines=[out[i] for i in _order(s, line_id, machines)] if machines else [],
                           unread_data_sheets=len(repo.unread_manuals(s, line_id)))


@router.get("/lines/{line_id}/machine-sizes", response_model=MachineSizesOut)
def machine_sizes(line_id: UUID, principal=Depends(require("plant:read"))):
    with tenant_db(principal) as s:
        return _sizes(s, line_id)


def _read(data: bytes) -> Optional[repo.Sheet]:
    try:
        got = read_size(read_pdf(data, max_pages=MAX_PAGES).pages)
    except ManualPdfError:
        return None                                  # not a PDF this can read: it states nothing
    return repo.Sheet(**vars(got)) if got else None


@router.post("/lines/{line_id}/machine-sizes/read-data-sheets", response_model=MachineSizesOut)
def read_data_sheets(line_id: UUID, principal=Depends(require("plant:write"))):
    with tenant_db(principal) as s:
        unread = repo.unread_manuals(s, line_id)
    read = []
    for manual in unread:                            # outside the transaction: reading a PDF takes a moment
        try:
            read.append((manual, _read(get_documents().get(manual.storage_ref, principal.tenant_id))))
        except DocumentNotFound:
            read.append((manual, None))
    with tenant_db(principal) as s:
        for manual, sheet in read:
            repo.save_sheet(s, manual.machine_id, manual.document_id, sheet)
        return _sizes(s, line_id)
