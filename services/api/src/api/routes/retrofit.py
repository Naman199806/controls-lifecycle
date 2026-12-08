"""Retrofit pack (brief 84): spare PLC I/O, wiring sketch, bill of materials and PLC change note.

GET  /retrofit/sensors                       sensors from the spec catalog the form can offer
GET  /machines/{id}/retrofit/io              free / used / verify-on-site channels per I/O card
POST /machines/{id}/retrofit/pack            sketch (data + SVG), BOM, PLC change note for one sensor
POST /machines/{id}/retrofit/pack/pdf        the same pack as a printable PDF page

Fixed rules decide (``rules.spare_io``, ``rules.wiring``); every check cites its source. Channel use is
read from the machine's imported L5X program (tags, aliases, logic); AML and GX Works exports carry no
tag data, so their channels are "verify on site". A pack is generated on request and not stored: its
``proposal_inputs`` can be attached to a proposal's inputs JSON. Read-only: the PLC change note is
documentation only, and nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from rules import selection, spare_io, wiring

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["retrofit"])
log = logging.getLogger("api.retrofit")

MAX_DEVICES = 500
MAX_PROGRAMS = 3                       # L5X documents read per machine
MAX_PROGRAM_BYTES = 30 * 1024 * 1024


# ---- machine data -----------------------------------------------------------------------------

@dataclass
class MachineIo:
    machine_id: UUID
    machine_name: str
    plant_id: Optional[UUID]
    cards: list[spare_io.Card]
    usage: Optional[spare_io.IoUsage]
    site: selection.SiteContext = field(default_factory=selection.SiteContext)


def merge_usage(usages: list[spare_io.IoUsage]) -> Optional[spare_io.IoUsage]:
    if not usages:
        return None
    return spare_io.IoUsage(has_tag_data=any(u.has_tag_data for u in usages),
                            source="; ".join(u.source for u in usages),
                            uses=[x for u in usages for x in u.uses],
                            word_access=[x for u in usages for x in u.word_access])


def load_machine_io(s: Any, machine_id: UUID, tenant_id: str) -> MachineIo:
    """Cards from the machine's devices, channel use from its L5X programs, the plant's shelf. Bounded."""
    import store
    from jobqueue import get_documents
    from parser import analyze_logic

    from .selection import site_context

    machine = store.machines.get(s, machine_id)       # 404 for a missing or other-tenant machine
    stored = list(store.devices.list_by_machine(s, machine_id, limit=MAX_DEVICES).items)
    cards = spare_io.cards_from_devices([d.device for d in stored])

    usages: list[spare_io.IoUsage] = []
    doc_ids = list(dict.fromkeys(d.source_document_id for d in stored if getattr(d, "source_document_id", None)))
    for doc_id in doc_ids[:MAX_PROGRAMS]:
        try:
            doc = store.documents.get(s, doc_id)
            if getattr(doc, "kind", "l5x") not in ("l5x", None):
                continue
            ref = doc.storage_ref
            if ref.startswith(f"{tenant_id}/"):      # machine ingest stores "<tenant>/<ref>"
                ref = ref[len(tenant_id) + 1:]
            raw = get_documents().get(ref, tenant_id)
            if len(raw) > MAX_PROGRAM_BYTES:
                continue
            usages.append(spare_io.usage_from_logic(analyze_logic(raw)))
        except store.StoreNotFound:
            continue
        except Exception as exc:  # noqa: BLE001 - not an L5X or unreadable: its channels stay "verify on site"
            log.warning("retrofit_program_unreadable", extra={"error_class": type(exc).__name__})

    plant_id = None
    site = selection.SiteContext()
    try:
        plant_id = store.lines.get(s, machine.line_id).plant_id
        site = site_context(store.alerts.scan_facts(s), plant_id)
    except Exception as exc:  # noqa: BLE001 - no shelf data: the BOM shows 0 on the shelf
        log.warning("retrofit_site_unavailable", extra={"error_class": type(exc).__name__})
    return MachineIo(machine_id=machine.id, machine_name=machine.name, plant_id=plant_id, cards=cards,
                     usage=merge_usage(usages), site=site)


def get_machine_loader() -> Callable[[Any, UUID], MachineIo]:
    """Overridable in tests. Returns (principal, machine_id) -> MachineIo."""
    def _load(principal, machine_id: UUID) -> MachineIo:
        with tenant_db(principal) as s:
            return load_machine_io(s, machine_id, principal.tenant_id)
    return _load


# ---- schemas ----------------------------------------------------------------------------------

class SensorChoice(BaseModel):
    catalog_number: str
    manufacturer: str
    description: str
    category: str
    outputs: list[str]
    connector: str
    mounting: str
    supply_v: tuple[float, float]
    lifecycle_status: str


class SensorOptionsOut(BaseModel):
    catalog_version: str
    synthetic_catalog: bool
    sensors: list[SensorChoice]
    outputs: list[str]
    connectors: list[str]
    mountings: list[str]


class SpareIoOut(spare_io.SpareIoReport):
    machine_id: UUID
    machine_name: str


class PackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card: str = Field(min_length=1, max_length=200, description="I/O card (module) name on this machine")
    channel: int = Field(ge=0, le=255)
    sensor_catalog_number: Optional[str] = Field(default=None, max_length=80,
                                                 description="A sensor from the spec catalog (brief 79 selection)")
    sensor_output: Optional[selection.Output] = Field(default=None, description="Which of its outputs to wire")
    sensor: Optional[wiring.SensorSpec] = Field(default=None, description="Or type the sensor's details in")
    tag_name: Optional[str] = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _one_sensor(self):
        if (self.sensor_catalog_number is None) == (self.sensor is None):
            raise ValueError("give sensor_catalog_number or sensor, not both")
        return self


class PackOut(wiring.RetrofitPack):
    machine_id: UUID
    machine_name: str
    svg: str = Field(description="The wiring sketch as a standalone SVG")
    proposal_inputs: dict[str, Any] = Field(description="Summary to attach to a proposal's inputs JSON")


# ---- helpers ----------------------------------------------------------------------------------

def _need_read(principal) -> None:
    if not principal.has_scope("plant:read"):
        raise HTTPException(403, "Missing scope: plant:read")


def _report(mio: MachineIo, signal: Optional[str] = None, output: Optional[str] = None) -> spare_io.SpareIoReport:
    return spare_io.find_spare_io(mio.cards, mio.usage, want=signal, sensor_output=output)  # type: ignore[arg-type]


def build_pack(mio: MachineIo, body: PackIn) -> PackOut:
    try:
        if body.sensor is not None:
            sensor = body.sensor.model_copy(update={"from_catalog": False})
        else:
            sensor = wiring.sensor_from_catalog(body.sensor_catalog_number or "", body.sensor_output)
        report = _report(mio)
        card = next((c for c in report.cards if c.name.casefold() == body.card.casefold()), None)
        if card is None:
            raise HTTPException(422, f"{body.card} is not a known I/O card on this machine.")
        pack = wiring.build_retrofit_pack(card, body.channel, sensor, site=mio.site, tag_name=body.tag_name,
                                          machine_name=mio.machine_name)
    except wiring.RetrofitInputError as exc:
        raise HTTPException(422, exc.message) from None
    inputs = {
        "kind": "retrofit_pack", "policy_version": pack.policy_version, "machine_id": str(mio.machine_id),
        "card": pack.card, "card_catalog_number": pack.card_catalog_number, "channel": pack.channel.channel,
        "address": pack.channel.address, "channel_status": pack.channel.status,
        "sensor": pack.sensor.catalog_number, "sensor_output": pack.sensor.output, "signal_ok": pack.signal_ok,
        "tag_name": pack.plc_note.tag_name,
        "bom": [{"item": b.item, "catalog_number": b.catalog_number, "qty": b.qty, "on_shelf_qty": b.on_shelf_qty}
                for b in pack.bom],
    }
    return PackOut(**pack.model_dump(), machine_id=mio.machine_id, machine_name=mio.machine_name,
                   svg=wiring.render_svg(pack), proposal_inputs=inputs)


# ---- PDF --------------------------------------------------------------------------------------

def render_pack_pdf(pack: PackOut) -> bytes:
    """One landscape A4 page: header, sketch, checks, bill of materials, PLC change note, citations."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    w, h = landscape(A4)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(w, h), pageCompression=0)
    c.setTitle(f"Retrofit pack - {pack.machine_name}")
    ink, muted = colors.HexColor("#1b1d21"), colors.HexColor("#5b6170")
    m = 12 * mm
    y = h - m

    c.setFillColor(colors.HexColor("#fff4e5"))
    c.setStrokeColor(colors.HexColor("#f0b860"))
    c.roundRect(m, y - 30, w - 2 * m, 30, 4, fill=1, stroke=1)
    c.setFillColor(ink)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(m + 8, y - 19, pack.header)
    y -= 46
    c.setFont("Helvetica-Bold", 14)
    c.drawString(m, y, f"Retrofit pack: {pack.sensor.catalog_number} on {pack.machine_name}")
    y -= 14
    c.setFont("Helvetica", 9)
    c.setFillColor(muted)
    c.drawString(m, y, f"{pack.sketch.card_label} · channel {pack.channel.channel} · {pack.channel.address} "
                       f"({pack.channel.status}) · {pack.policy_version}")
    y -= 22

    # sketch
    rows = pack.sketch.wires
    x_sensor, x_term, x_dest = m, m + 250, m + 400
    c.setFillColor(colors.HexColor("#f6f7f9"))
    c.setStrokeColor(colors.HexColor("#d5d8de"))
    c.roundRect(x_sensor, y - 22 * len(rows) - 8, 170, 22 * len(rows) + 14, 4, fill=1, stroke=1)
    c.setFillColor(ink)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x_sensor + 6, y - 2, pack.sketch.sensor_label[:40])
    for i, wire in enumerate(rows):
        yy = y - 18 - i * 22
        col = colors.HexColor(wiring.WIRE_HEX.get(wire.colour_code, "#1b1d21"))
        c.setFillColor(col)
        c.circle(x_sensor + 170, yy, 4, fill=1, stroke=0)
        c.setFillColor(ink)
        c.setFont("Courier", 8)
        c.drawRightString(x_sensor + 160, yy - 3, f"{'pin ' + str(wire.pin) if wire.pin else 'core'} {wire.colour_code}")
        c.setStrokeColor(col)
        c.setLineWidth(3)
        if wire.terminal:
            c.line(x_sensor + 174, yy, x_term, yy)
            c.line(x_term + 70, yy, x_dest, yy)
            c.setLineWidth(0.8)
            c.setStrokeColor(ink)
            c.rect(x_term, yy - 8, 70, 16)
            c.setFont("Courier-Bold", 8)
            c.drawCentredString(x_term + 35, yy - 3, wire.terminal)
            c.setFont("Helvetica", 8)
            c.drawString(x_dest + 6, yy - 3, f"{wire.destination}  ({wire.purpose}, {wire.colour})"[:110])
        else:
            c.setDash(4, 3)
            c.line(x_sensor + 174, yy, x_sensor + 210, yy)
            c.setDash()
            c.setFont("Helvetica", 8)
            c.setFillColor(muted)
            c.drawString(x_sensor + 214, yy - 3, f"{wire.purpose}: {wire.note}")
            c.setFillColor(ink)
        c.setLineWidth(1)
    y -= 22 * len(rows) + 22

    def lines(title: str, items: list[str], size: float = 8, bold_first: bool = False):
        nonlocal y
        c.setFillColor(ink)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(m, y, title)
        y -= 12
        c.setFont("Helvetica", size)
        for text in items:
            for chunk in [text[i:i + 170] for i in range(0, max(len(text), 1), 170)]:
                c.drawString(m + 4, y, chunk)
                y -= size + 3

    lines("Rule checks", [f"{'Pass' if k.passed else 'Fail'} · {k.label}: {k.detail}" for k in pack.checks]
          + [f"Warning: {wtext}" for wtext in pack.warnings])
    y -= 4
    lines("Power and fusing", [pack.sketch.power_note, pack.sketch.fusing_note, pack.sketch.terminal_note])
    y -= 4
    lines("Bill of materials", [
        f"{b.qty} x {b.catalog_number} · {b.manufacturer} · {b.description} · on shelf {b.on_shelf_qty}"
        f" · {b.lifecycle_status} ({b.lifecycle_from})" for b in pack.bom])
    y -= 4
    lines("PLC change note (documentation only)", pack.plc_note.text.strip().splitlines())
    y -= 4
    c.setFillColor(muted)
    lines("Sources", pack.sketch.citations, size=7)
    c.showPage()
    c.save()
    return buf.getvalue()


# ---- routes -----------------------------------------------------------------------------------

@router.get("/retrofit/sensors", response_model=SensorOptionsOut)
def retrofit_sensors(principal=Depends(require("plant:read"))) -> SensorOptionsOut:
    _need_read(principal)
    cat = selection.default_spec_catalog()
    sensors = [SensorChoice(catalog_number=p.catalog_number, manufacturer=p.manufacturer, description=p.description,
                            category=p.category, outputs=list(p.outputs), connector=p.connector, mounting=p.mounting,
                            supply_v=p.supply_v, lifecycle_status=p.lifecycle_status)
               for p in cat.parts if p.lifecycle_status != "Discontinued"]
    return SensorOptionsOut(catalog_version=cat.version, synthetic_catalog=cat.synthetic, sensors=sensors,
                            outputs=list(selection.OUTPUTS), connectors=["m8_3", "m8_4", "m12_4", "m12_5", "cable"],
                            mountings=list(selection.MOUNTINGS))


@router.get("/machines/{machine_id}/retrofit/io", response_model=SpareIoOut)
async def retrofit_io(machine_id: UUID,
                      signal: Optional[spare_io.Signal] = Query(default=None, description="DI, DO, AI or AO"),
                      sensor_output: Optional[selection.Output] = Query(default=None),
                      principal=Depends(require("plant:read")),
                      loader=Depends(get_machine_loader)) -> SpareIoOut:
    _need_read(principal)
    mio = await run_in_threadpool(loader, principal, machine_id)
    report = _report(mio, signal, sensor_output)
    log.info("retrofit.io", extra={"event": "retrofit.io", "cards": report.counts.cards,
                                   "free": report.counts.free, "verify": report.counts.verify})
    return SpareIoOut(**report.model_dump(), machine_id=mio.machine_id, machine_name=mio.machine_name)


@router.post("/machines/{machine_id}/retrofit/pack", response_model=PackOut)
async def retrofit_pack(machine_id: UUID, body: PackIn, principal=Depends(require("plant:read")),
                        loader=Depends(get_machine_loader)) -> PackOut:
    _need_read(principal)
    mio = await run_in_threadpool(loader, principal, machine_id)
    out = build_pack(mio, body)
    log.info("retrofit.pack", extra={"event": "retrofit.pack", "signal_ok": out.signal_ok,
                                     "channel_status": out.channel.status, "bom_lines": len(out.bom)})
    return out


@router.post("/machines/{machine_id}/retrofit/pack/pdf", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
async def retrofit_pack_pdf(machine_id: UUID, body: PackIn, principal=Depends(require("plant:read")),
                            loader=Depends(get_machine_loader)) -> Response:
    _need_read(principal)
    mio = await run_in_threadpool(loader, principal, machine_id)
    out = build_pack(mio, body)
    pdf = await run_in_threadpool(render_pack_pdf, out)
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", f"retrofit-{out.card}-ch{out.channel.channel}.pdf")
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


__all__ = ["MachineIo", "PackIn", "PackOut", "SpareIoOut", "build_pack", "get_machine_loader", "load_machine_io",
           "merge_usage", "render_pack_pdf", "router"]
