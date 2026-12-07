"""API v2 routes: storeroom import, matching, nameplate extraction, copilot.

Read-only toward plant systems. Matching is deterministic (parser package); AI only
proposes and explains. Contract: tasks/api-contract-v2.md.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import PurePath
from typing import Literal, Optional

from ai.features.copilot import answer as copilot_answer
from ai.core.llm import LLMClient, Message
from ai.features.nameplate import NameplateExtractionError, NameplateInputError, extract_nameplate
from ai.features.copilot import PlantContext
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from parser import (
    Device,
    StoreroomItem,
    StoreroomParseError,
    import_storeroom_csv,
    match_installed_base,
)
from pydantic import BaseModel, Field, field_validator

from .ai_deps import get_llm_dep
from .common import MAX_BYTES, check_auth, read_upload

NAMEPLATE_MAX_BYTES = 10 * 1024 * 1024
MAX_DEVICES = 5000
MAX_ITEMS = 20000

router = APIRouter(dependencies=[Depends(check_auth)])


# ---------- models ----------

class DeviceIn(BaseModel):
    name: str
    catalog_number: str
    series: Optional[str] = None
    raw_catalog_number: str
    vendor: Optional[str] = None
    firmware: Optional[str] = None
    parent: Optional[str] = None
    slot: Optional[int] = None
    address: Optional[str] = None
    keying: Optional[str] = None
    inhibited: bool = False
    is_controller: bool = False

    def to_device(self) -> Device:
        data = self.model_dump()
        data["vendor"] = data["vendor"] or ""
        return Device(**data)


class StoreroomItemModel(BaseModel):
    catalog_number: str
    series: Optional[str] = None
    raw_catalog_number: str
    description: Optional[str] = None
    manufacturer: Optional[str] = None
    qty_on_hand: int = 0
    bin_location: Optional[str] = None
    min_qty: Optional[int] = None
    unit_cost: Optional[str] = None

    @field_validator("unit_cost")
    @classmethod
    def _decimal_string(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        try:
            Decimal(v)
        except InvalidOperation:
            raise ValueError("unit_cost must be a decimal string")
        return v

    @classmethod
    def from_item(cls, item: StoreroomItem) -> "StoreroomItemModel":
        return cls(
            catalog_number=item.catalog_number,
            series=item.series,
            raw_catalog_number=item.raw_catalog_number,
            description=item.description,
            manufacturer=item.manufacturer,
            qty_on_hand=item.qty_on_hand,
            bin_location=item.bin_location,
            min_qty=item.min_qty,
            unit_cost=None if item.unit_cost is None else str(item.unit_cost),
        )

    def to_item(self) -> StoreroomItem:
        data = self.model_dump()
        data["unit_cost"] = None if self.unit_cost is None else Decimal(self.unit_cost)
        return StoreroomItem(**data)


class RejectedRowOut(BaseModel):
    row: int
    reason: str


class StoreroomImportResponse(BaseModel):
    items: list[StoreroomItemModel]
    rejected: list[RejectedRowOut]


class MatchRequest(BaseModel):
    devices: list[DeviceIn] = Field(max_length=MAX_DEVICES)
    items: list[StoreroomItemModel] = Field(max_length=MAX_ITEMS)


class MatchOut(BaseModel):
    device_name: str
    catalog_number: str
    series: Optional[str] = None
    match_type: Literal["exact", "series_mismatch", "no_spare"]
    qty_available: int
    bins: list[str]
    mismatch_series: list[Optional[str]]
    mismatch_qty: int
    mismatch_bins: list[str]


class MatchResponse(BaseModel):
    matches: list[MatchOut]


class NameplateOut(BaseModel):
    manufacturer: Optional[str] = None
    catalog_number: Optional[str] = None
    catalog_number_normalized: Optional[str] = None
    series: Optional[str] = None
    product_type: Optional[str] = None
    serial_number: Optional[str] = None
    firmware: Optional[str] = None
    voltage: Optional[str] = None
    current: Optional[str] = None
    frequency: Optional[str] = None
    date_code: Optional[str] = None
    confidence: dict[str, float] = {}
    overall_confidence: Optional[float] = None
    unreadable_fields: list[str] = []
    notes: list[str] = []


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=10000)


class CopilotRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    devices: list[DeviceIn] = Field(max_length=MAX_DEVICES)
    items: list[StoreroomItemModel] = Field(default_factory=list, max_length=MAX_ITEMS)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=50)


class CopilotResponse(BaseModel):
    text: str
    citations: list[str]
    tool_calls_made: list[str]


# ---------- helpers ----------

def _sniff_image(data: bytes) -> Optional[str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _match_out(m) -> MatchOut:
    return MatchOut(**m.to_dict())


# ---------- routes ----------

@router.post("/storeroom/import", response_model=StoreroomImportResponse)
async def storeroom_import(request: Request) -> StoreroomImportResponse:
    filename, data, _ = await read_upload(request, MAX_BYTES)
    if PurePath(filename.replace("\\", "/")).suffix.lower() != ".csv":
        raise HTTPException(415, "Storeroom import accepts .csv files only")
    try:
        result = await run_in_threadpool(import_storeroom_csv, data)
    except StoreroomParseError as exc:
        raise HTTPException(422, str(exc))
    return StoreroomImportResponse(
        items=[StoreroomItemModel.from_item(i) for i in result.items],
        rejected=[RejectedRowOut(row=r.row_number, reason=r.reason) for r in result.rejected],
    )


@router.post("/match", response_model=MatchResponse)
def match(body: MatchRequest) -> MatchResponse:
    matches = match_installed_base(
        [d.to_device() for d in body.devices], [i.to_item() for i in body.items]
    )
    return MatchResponse(matches=[_match_out(m) for m in matches])


@router.post("/nameplate", response_model=NameplateOut)
async def nameplate(request: Request, llm: LLMClient = Depends(get_llm_dep)) -> NameplateOut:
    _, data, fields = await read_upload(request, NAMEPLATE_MAX_BYTES, fields=("hint",))
    media_type = _sniff_image(data)
    if media_type is None:
        raise HTTPException(415, "Nameplate must be a JPEG, PNG or WebP image")
    hint = (fields.get("hint") or "").strip() or None
    try:
        p = await run_in_threadpool(extract_nameplate, llm, data, media_type, hint)
    except NameplateInputError as exc:
        raise HTTPException(415, str(exc))
    except NameplateExtractionError:
        raise HTTPException(502, "Could not read the nameplate; try a clearer photo")
    notes = ([p.notes] if p.notes else []) + list(p.warnings)
    return NameplateOut(
        manufacturer=p.manufacturer,
        catalog_number=p.catalog_number,
        catalog_number_normalized=p.catalog_number_normalized,
        series=p.series,
        product_type=p.product_type,
        serial_number=p.serial_number,
        firmware=p.firmware,
        voltage=p.voltage,
        current=p.current,
        frequency=p.frequency,
        date_code=p.date_code,
        confidence=dict(p.field_confidence),
        overall_confidence=p.overall_confidence,
        unreadable_fields=list(p.unreadable_fields),
        notes=notes,
    )


@router.post("/copilot/ask", response_model=CopilotResponse)
def copilot_ask(body: CopilotRequest, llm: LLMClient = Depends(get_llm_dep)) -> CopilotResponse:
    devices = [d.to_device() for d in body.devices]
    items = [i.to_item() for i in body.items]
    ctx = PlantContext(devices=devices, items=items, matches=match_installed_base(devices, items))
    history = [Message(role=h.role, text=h.text) for h in body.history]
    ans = copilot_answer(llm, body.question, ctx, history=history)
    return CopilotResponse(
        text=ans.text,
        citations=[str(c) for c in ans.citations],
        tool_calls_made=[t.name for t in ans.tool_calls_made],
    )
