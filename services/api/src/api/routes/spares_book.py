"""Spares per line (brief 198): parts list per machine, stock per plant, line coverage, low stock, reservations.

GET/POST /machines/{id}/parts, PATCH/DELETE /machine-parts/{id}, POST /machines/{id}/parts/import  parts list (BOM)
GET /plants/{id}/spares/where-used?catalog_number=                   every machine and line using a part
GET/PUT /plants/{id}/spares/stock, POST .../stock/import             stock: on hand, min, max, bin, cost
GET /lines/{id}/spares/coverage                                      "critical spares covered: 18 of 24" and the gaps
GET /plants/{id}/spares/low-stock(.csv)                              below minimum, with the quantity to reach max
POST /spares/stock/{id}/reserve, POST /spares/reservations/{id}/release,
POST /work-orders/{ref}/spares/close, GET /work-orders/{ref}/spares  reserve on a work order; close consumes

Quantities and gaps are plain arithmetic in ``api.spares_logic`` with cited reasons. Nothing here orders or pays
for a part, and nothing says a part is compatible or safe to install. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require
from ..spares_logic import LinePart, StockLevel, line_coverage, part_key, reorder_csv, reorder_qty, is_low

router = APIRouter(tags=["spares"])

MAX_CSV_BYTES = 2_000_000
MAX_CSV_ROWS = 5000


# ---- shapes ----------------------------------------------------------------------------------------

class PartOut(BaseModel):
    id: str
    machine_id: str
    vendor: str
    catalog_number: str = Field(description="As typed, e.g. 1756-L61/B.")
    base_catalog_number: str
    series: Optional[str]
    description: Optional[str]
    qty_installed: int
    critical: bool
    source: str


class PartIn(BaseModel):
    catalog_number: str = Field(min_length=1, max_length=100)
    vendor: str = Field("", max_length=120)
    description: Optional[str] = Field(None, max_length=300)
    qty_installed: int = Field(1, ge=1, le=10000)
    critical: bool = False
    source: str = Field("manual", pattern="^(manual|recommendation)$")


class PartPatch(BaseModel):
    qty_installed: Optional[int] = Field(None, ge=1, le=10000)
    critical: Optional[bool] = None
    vendor: Optional[str] = Field(None, max_length=120)
    description: Optional[str] = Field(None, max_length=300)


class Rejected(BaseModel):
    row: int
    reason: str


class PartsImported(BaseModel):
    written: int
    rejected: list[Rejected]


class WhereUsedOut(BaseModel):
    machine_id: str
    machine_name: str
    line_id: str
    line_name: str
    qty_installed: int
    critical: bool


class StockOut(BaseModel):
    id: str
    plant_id: str
    vendor: str
    catalog_number: str
    base_catalog_number: str
    series: Optional[str]
    description: Optional[str]
    on_hand: int
    reserved: int
    available: int
    min_qty: int
    max_qty: Optional[int]
    bin: Optional[str]
    unit_cost: Optional[str]
    lead_time_days: Optional[int]
    low: bool
    reorder_qty: int
    updated_at: datetime


class StockIn(BaseModel):
    catalog_number: str = Field(min_length=1, max_length=100)
    on_hand: Optional[int] = Field(None, ge=0)
    min_qty: Optional[int] = Field(None, ge=0)
    max_qty: Optional[int] = Field(None, ge=0)
    clear_max: bool = False
    bin: Optional[str] = Field(None, max_length=80)
    unit_cost: Optional[Decimal] = Field(None, ge=0)
    lead_time_days: Optional[int] = Field(None, ge=0, le=3650)
    vendor: Optional[str] = Field(None, max_length=120)
    description: Optional[str] = Field(None, max_length=300)


class MovementOut(BaseModel):
    kind: str
    delta: int
    on_hand_after: int
    work_order_ref: Optional[str]
    note: Optional[str]
    created_at: datetime


class GapOut(BaseModel):
    catalog_number: str
    vendor: str
    machines: list[str]
    installed: int
    available: int
    needed: int
    criticality: Optional[int]
    lifecycle_status: str
    lead_time_days: Optional[int]
    reasons: list[str] = Field(description="Each reason ends with (source: ...).")


class CoverageOut(BaseModel):
    line_id: str
    line_name: str
    covered: int
    total: int
    gaps: list[GapOut]
    note: str = "Covered means at least one available in the plant storeroom (or the minimum, if higher). Exact part and series."


class ReserveIn(BaseModel):
    work_order_ref: str = Field(min_length=1, max_length=80)
    qty: int = Field(ge=1, le=10000)


class ReservationOut(BaseModel):
    id: str
    stock_id: str
    plant_id: str
    catalog_number: str
    series: Optional[str]
    bin: Optional[str]
    work_order_ref: str
    qty: int
    status: str
    created_at: datetime
    closed_at: Optional[datetime]


def _display(base: str, series: Optional[str]) -> str:
    return f"{base}/{series}" if series else base


def _part_out(p: Any) -> PartOut:
    return PartOut(id=str(p.id), machine_id=str(p.machine_id), vendor=p.vendor, catalog_number=p.raw_catalog_number,
                   base_catalog_number=p.catalog_number, series=p.series, description=p.description,
                   qty_installed=p.qty_installed, critical=p.critical, source=p.source)


def _stock_out(st: Any) -> StockOut:
    avail = max(0, st.on_hand - st.reserved)
    return StockOut(
        id=str(st.id), plant_id=str(st.plant_id), vendor=st.vendor, catalog_number=_display(st.catalog_number, st.series),
        base_catalog_number=st.catalog_number, series=st.series, description=st.description, on_hand=st.on_hand,
        reserved=st.reserved, available=avail, min_qty=st.min_qty, max_qty=st.max_qty, bin=st.bin,
        unit_cost=None if st.unit_cost is None else str(st.unit_cost), lead_time_days=st.lead_time_days,
        low=is_low(st.on_hand, st.reserved, st.min_qty), reorder_qty=reorder_qty(st.on_hand, st.reserved, st.min_qty, st.max_qty),
        updated_at=st.updated_at)


def _res_out(r: Any) -> ReservationOut:
    return ReservationOut(id=str(r.id), stock_id=str(r.stock_id), plant_id=str(r.plant_id),
                          catalog_number=_display(r.catalog_number, r.series), series=r.series, bin=r.bin,
                          work_order_ref=r.work_order_ref, qty=r.qty, status=r.status, created_at=r.created_at,
                          closed_at=r.closed_at)


# ---- CSV reading -----------------------------------------------------------------------------------

_PART_COLS = {
    "catalog_number": ("catalog_number", "catalog", "part", "part_number", "partnumber", "part_no", "pn", "catalog_no"),
    "vendor": ("vendor", "manufacturer", "make", "brand"),
    "description": ("description", "desc", "name"),
    "qty_installed": ("qty_installed", "qty", "quantity", "installed", "count"),
    "critical": ("critical", "is_critical", "criticality"),
    "on_hand": ("on_hand", "onhand", "qty_on_hand", "stock", "quantity_on_hand", "qty"),
    "min_qty": ("min", "min_qty", "minimum", "reorder_point"),
    "max_qty": ("max", "max_qty", "maximum"),
    "bin": ("bin", "location", "bin_location", "storeroom_location"),
    "unit_cost": ("unit_cost", "cost", "price", "unit_price"),
    "lead_time_days": ("lead_time_days", "lead_time", "leadtime"),
}
_YES = {"yes", "y", "true", "1", "critical", "x"}


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (h or "").strip().lower()).strip("_")


def _read_csv(data: bytes, wanted: tuple[str, ...]) -> list[dict[str, Any]]:
    if len(data) > MAX_CSV_BYTES:
        raise HTTPException(413, "file is too large (2 MB at most)")
    text = data.decode("utf-8-sig", errors="replace")
    rd = csv.reader(io.StringIO(text))
    try:
        header = [_norm_header(h) for h in next(rd)]
    except StopIteration:
        raise HTTPException(422, "the file is empty") from None
    col: dict[str, int] = {}
    for field in wanted:
        for alias in _PART_COLS[field]:
            if alias in header and field not in col and alias not in [header[i] for i in col.values()]:
                col[field] = header.index(alias)
                break
    if "catalog_number" not in col:
        raise HTTPException(422, "no catalog number column found (use a header like catalog_number or part_number)")
    out: list[dict[str, Any]] = []
    for n, row in enumerate(rd, start=2):
        if not any(c.strip() for c in row):
            continue
        if len(out) >= MAX_CSV_ROWS:
            raise HTTPException(422, f"at most {MAX_CSV_ROWS} rows per file")
        item: dict[str, Any] = {"row": n}
        for field, i in col.items():
            v = row[i].strip() if i < len(row) else ""
            item[field] = v if v != "" else None
        out.append(item)
    return out


def _yes(v: Optional[str]) -> bool:
    return (v or "").strip().lower() in _YES


# ---- parts list ------------------------------------------------------------------------------------

@router.get("/machines/{machine_id}/parts", response_model=list[PartOut])
def list_parts(machine_id: UUID, principal=Depends(require("plant:read"))) -> list[PartOut]:
    from store import spares_book

    with tenant_db(principal) as s:
        return [_part_out(p) for p in spares_book.bom_list(s, machine_id)]


@router.post("/machines/{machine_id}/parts", status_code=201, response_model=PartOut)
def add_part(machine_id: UUID, body: PartIn, principal=Depends(require("inventory:write"))) -> PartOut:
    from store import spares_book

    with tenant_db(principal) as s:
        return _part_out(spares_book.bom_add(s, machine_id, body.catalog_number, vendor=body.vendor,
                                             description=body.description, qty_installed=body.qty_installed,
                                             critical=body.critical, source=body.source))


@router.patch("/machine-parts/{part_id}", response_model=PartOut)
def update_part(part_id: UUID, body: PartPatch, principal=Depends(require("inventory:write"))) -> PartOut:
    from store import spares_book

    with tenant_db(principal) as s:
        return _part_out(spares_book.bom_update(s, part_id, **body.model_dump(exclude_unset=True)))


@router.delete("/machine-parts/{part_id}", status_code=204)
def remove_part(part_id: UUID, principal=Depends(require("inventory:write"))) -> Response:
    from store import spares_book

    with tenant_db(principal) as s:
        spares_book.bom_remove(s, part_id)
    return Response(status_code=204)


@router.post("/machines/{machine_id}/parts/import", response_model=PartsImported)
def import_parts(machine_id: UUID, file: UploadFile = File(...),
                 principal=Depends(require("inventory:write"))) -> PartsImported:
    from store import spares_book
    from store.errors import StoreInvalidInput

    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(415, "the parts list must be a .csv file")
    items = _read_csv(file.file.read(MAX_CSV_BYTES + 1), ("catalog_number", "vendor", "description", "qty_installed", "critical"))
    written, rejected = 0, []
    with tenant_db(principal) as s:
        spares_book.bom_list(s, machine_id)  # 404 before writing anything
        for it in items:
            try:
                with s.conn.begin_nested():
                    spares_book.bom_add(s, machine_id, it["catalog_number"] or "", vendor=it.get("vendor") or "",
                                        description=it.get("description"), qty_installed=it.get("qty_installed") or 1,
                                        critical=_yes(it.get("critical")), source="csv")
                written += 1
            except StoreInvalidInput as e:
                rejected.append(Rejected(row=it["row"], reason=str(e)))
    return PartsImported(written=written, rejected=rejected)


@router.get("/plants/{plant_id}/spares/where-used", response_model=list[WhereUsedOut])
def where_used(plant_id: UUID, catalog_number: str = Query(min_length=1, max_length=100),
               principal=Depends(require("plant:read"))) -> list[WhereUsedOut]:
    from store import plants, spares_book

    with tenant_db(principal) as s:
        plants.get(s, plant_id)
        return [WhereUsedOut(machine_id=str(u.machine_id), machine_name=u.machine_name, line_id=str(u.line_id),
                             line_name=u.line_name, qty_installed=u.qty_installed, critical=u.critical)
                for u in spares_book.where_used(s, catalog_number, plant_id=plant_id)]


# ---- stock -----------------------------------------------------------------------------------------

@router.get("/plants/{plant_id}/spares/stock", response_model=list[StockOut])
def list_stock(plant_id: UUID, principal=Depends(require("plant:read"))) -> list[StockOut]:
    from store import spares_book

    with tenant_db(principal) as s:
        return [_stock_out(st) for st in spares_book.stock_list(s, plant_id)]


@router.put("/plants/{plant_id}/spares/stock", response_model=StockOut)
def set_stock(plant_id: UUID, body: StockIn, principal=Depends(require("inventory:write"))) -> StockOut:
    """A manual count or an edit of min, max, bin, cost: only the fields sent change."""
    from store import spares_book

    with tenant_db(principal) as s:
        return _stock_out(spares_book.stock_set(
            s, plant_id, body.catalog_number, on_hand=body.on_hand, min_qty=body.min_qty, max_qty=body.max_qty,
            set_max=body.clear_max or body.max_qty is not None, bin=body.bin, unit_cost=body.unit_cost,
            lead_time_days=body.lead_time_days, vendor=body.vendor, description=body.description))


@router.post("/plants/{plant_id}/spares/stock/import", response_model=PartsImported)
def import_stock(plant_id: UUID, file: UploadFile = File(...),
                 principal=Depends(require("inventory:write"))) -> PartsImported:
    """Storeroom or CMMS export as CSV. Rows upsert by part; a bad row is reported and the rest still land."""
    from store import spares_book

    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(415, "the stock file must be a .csv file")
    items = _read_csv(file.file.read(MAX_CSV_BYTES + 1), ("catalog_number", "vendor", "description", "on_hand", "min_qty",
                                                          "max_qty", "bin", "unit_cost", "lead_time_days"))
    with tenant_db(principal) as s:
        written, rejected = spares_book.stock_import(s, plant_id, items)
    return PartsImported(written=written, rejected=[Rejected(**r) for r in rejected])


@router.get("/spares/stock/{stock_id}/movements", response_model=list[MovementOut])
def stock_movements(stock_id: UUID, principal=Depends(require("plant:read"))) -> list[MovementOut]:
    from store import spares_book

    with tenant_db(principal) as s:
        return [MovementOut(kind=m.kind, delta=m.delta, on_hand_after=m.on_hand_after, work_order_ref=m.work_order_ref,
                            note=m.note, created_at=m.created_at) for m in spares_book.movements(s, stock_id)]


# ---- coverage and low stock ------------------------------------------------------------------------

@router.get("/lines/{line_id}/spares/coverage", response_model=CoverageOut)
def line_coverage_route(line_id: UUID, principal=Depends(require("plant:read"))) -> CoverageOut:
    from store import lines, spares_book

    with tenant_db(principal) as s:
        line = lines.get(s, line_id)
        parts = spares_book.line_parts(s, line_id)
        stock = {part_key(st.catalog_number, st.series): StockLevel(st.on_hand, st.reserved, st.min_qty, st.lead_time_days, st.bin)
                 for st in spares_book.stock_list(s, line.plant_id)}
    cov = line_coverage(
        [LinePart(key=part_key(p.catalog_number, p.series), catalog_number=_display(p.catalog_number, p.series), vendor=p.vendor,
                  machine_id=str(p.machine_id), machine_name=p.machine_name, qty_installed=p.qty_installed,
                  criticality=p.criticality, lifecycle_status=p.lifecycle_status, lifecycle_source_url=p.lifecycle_source_url)
         for p in parts], stock)
    return CoverageOut(line_id=str(line_id), line_name=line.name, covered=cov.covered, total=cov.total,
                       gaps=[GapOut(catalog_number=g.catalog_number, vendor=g.vendor, machines=g.machines, installed=g.installed,
                                    available=g.have, needed=g.needed, criticality=g.criticality,
                                    lifecycle_status=g.lifecycle_status, lead_time_days=g.lead_time_days, reasons=g.reasons)
                             for g in cov.gaps])


def _low(principal, plant_id: UUID) -> tuple[str, list[StockOut]]:
    from store import plants, spares_book

    with tenant_db(principal) as s:
        name = plants.get(s, plant_id).name
        items = [_stock_out(st) for st in spares_book.stock_list(s, plant_id)]
    low = [i for i in items if i.low]
    low.sort(key=lambda i: (i.available - i.min_qty, i.catalog_number))
    return name, low


@router.get("/plants/{plant_id}/spares/low-stock", response_model=list[StockOut])
def low_stock(plant_id: UUID, principal=Depends(require("plant:read"))) -> list[StockOut]:
    """Below minimum (reservations taken out), most short first, each with the quantity to reach max."""
    return _low(principal, plant_id)[1]


@router.get("/plants/{plant_id}/spares/low-stock.csv", response_class=Response,
            responses={200: {"content": {"text/csv": {}}, "description": "The low-stock list for purchasing."}})
def low_stock_csv(plant_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    """For purchasing to pick up. Nothing is ordered or paid from here."""
    name, low = _low(principal, plant_id)
    body = reorder_csv([{"catalog_number": i.catalog_number, "vendor": i.vendor, "description": i.description, "bin": i.bin,
                         "on_hand": i.on_hand, "reserved": i.reserved, "min": i.min_qty, "max": i.max_qty,
                         "reorder_qty": i.reorder_qty, "unit_cost": i.unit_cost, "lead_time_days": i.lead_time_days}
                        for i in low])
    slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower() or "plant"
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="low-stock-{slug}.csv"'})


# ---- reservations ----------------------------------------------------------------------------------

@router.post("/spares/stock/{stock_id}/reserve", status_code=201, response_model=ReservationOut)
def reserve_part(stock_id: UUID, body: ReserveIn, principal=Depends(require("inventory:write"))) -> ReservationOut:
    from store import spares_book

    with tenant_db(principal) as s:
        return _res_out(spares_book.reserve(s, stock_id, body.work_order_ref, body.qty))


@router.post("/spares/reservations/{reservation_id}/release", response_model=ReservationOut)
def release_reservation(reservation_id: UUID, principal=Depends(require("inventory:write"))) -> ReservationOut:
    from store import spares_book

    with tenant_db(principal) as s:
        return _res_out(spares_book.release(s, reservation_id))


@router.get("/work-orders/{work_order_ref}/spares", response_model=list[ReservationOut])
def order_reservations(work_order_ref: str, principal=Depends(require("plant:read"))) -> list[ReservationOut]:
    from store import spares_book

    with tenant_db(principal) as s:
        return [_res_out(r) for r in spares_book.reservations_for_order(s, work_order_ref)]


@router.post("/work-orders/{work_order_ref}/spares/close", response_model=list[ReservationOut])
def close_order(work_order_ref: str, principal=Depends(require("inventory:write"))) -> list[ReservationOut]:
    """The order closed: its open reservations are used up and on hand drops. Calling it twice takes nothing more."""
    from store import spares_book

    with tenant_db(principal) as s:
        return [_res_out(r) for r in spares_book.close_order(s, work_order_ref)]


@router.get("/plants/{plant_id}/spares/reservations", response_model=list[ReservationOut])
def plant_reservations(plant_id: UUID, open_only: bool = True,
                       principal=Depends(require("plant:read"))) -> list[ReservationOut]:
    from store import spares_book

    with tenant_db(principal) as s:
        return [_res_out(r) for r in spares_book.reservations_for_plant(s, plant_id, open_only=open_only)]
