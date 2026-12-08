"""Schemas for persistent machines and their devices (api-contract-v3)."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator
from rules import require_machine_category

from .ingest import DeviceOut

CATEGORY_DOC = "Machine category from data/taxonomy/equipment.yml (compressor, robot_cell, cnc_machine...)"
OEM_DOC = "Who built the machine, full name (\"Atlas Copco\"). With model it finds the machine's own lifecycle."
MODEL_DOC = "The OEM's model (\"GA37\")"


def _category(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    try:
        return require_machine_category(v)
    except ValueError as exc:
        raise ValueError(str(exc)) from None


def _text(v: Optional[str]) -> Optional[str]:
    v = None if v is None else v.strip()
    return v or None


class MachineCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    criticality: Optional[int] = Field(default=None, ge=1, le=5)
    downtime_cost_per_hour: Optional[float] = Field(default=None, ge=0)
    category: Optional[str] = Field(default=None, max_length=40, description=CATEGORY_DOC)
    oem: Optional[str] = Field(default=None, max_length=200, description=OEM_DOC)
    model: Optional[str] = Field(default=None, max_length=200, description=MODEL_DOC)

    _cat = field_validator("category")(_category)
    _txt = field_validator("oem", "model")(_text)


class MachineUpdate(BaseModel):
    """PATCH body: only the fields sent change. null clears criticality, downtime cost, oem or model."""
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    criticality: Optional[int] = Field(default=None, ge=1, le=5)
    downtime_cost_per_hour: Optional[float] = Field(default=None, ge=0)
    category: Optional[str] = Field(default=None, max_length=40, description=CATEGORY_DOC)
    oem: Optional[str] = Field(default=None, max_length=200, description=OEM_DOC)
    model: Optional[str] = Field(default=None, max_length=200, description=MODEL_DOC)

    _cat = field_validator("category")(_category)
    _txt = field_validator("oem", "model")(_text)

    def changes(self) -> dict:
        """The fields the client sent. name and category cannot be null."""
        sent = self.model_dump(exclude_unset=True)
        for k in ("name", "category"):
            if k in sent and sent[k] is None:
                raise ValueError(f"{k} cannot be null")
        return sent


class MachineOut(BaseModel):
    id: str
    line_id: str
    name: str
    criticality: Optional[int] = None
    downtime_cost_per_hour: Optional[float] = None
    # Always set in responses ("other" when not categorized); no schema default so clients written before
    # brief 70 that build MachineOut values by hand keep compiling.
    category: Optional[str] = Field(default=None, description=CATEGORY_DOC)
    oem: Optional[str] = Field(default=None, description=OEM_DOC)
    model: Optional[str] = Field(default=None, description=MODEL_DOC)


class MachinePage(BaseModel):
    items: list[MachineOut]
    next_cursor: Optional[str] = None


class StoredDeviceOut(BaseModel):
    id: str
    machine_id: str
    device: DeviceOut
    source: Optional[str] = None
    source_document_id: Optional[str] = None
    confidence: Optional[float] = None
    # In the v3 contract but not yet in the store (see PR integration notes).
    oem: Optional[str] = None
    model: Optional[str] = None
    serial: Optional[str] = None
    category: Optional[str] = None
    first_seen_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None


class DevicePage(BaseModel):
    items: list[StoredDeviceOut]
    next_cursor: Optional[str] = None


def machine_out(m) -> MachineOut:
    cost = m.downtime_cost_per_hour
    return MachineOut(
        id=str(m.id),
        line_id=str(m.line_id),
        name=m.name,
        criticality=m.criticality,
        downtime_cost_per_hour=None if cost is None else float(cost),
        category=getattr(m, "category", None) or "other",
        oem=getattr(m, "oem", None),
        model=getattr(m, "model", None),
    )


def _opt_str(v) -> Optional[str]:
    return None if v is None else str(v)


def device_out(d) -> StoredDeviceOut:
    conf = getattr(d, "confidence", None)
    return StoredDeviceOut(
        id=str(d.id),
        machine_id=str(d.machine_id),
        device=DeviceOut(**asdict(d.device)),
        source=_opt_str(getattr(d, "source", None)),
        source_document_id=_opt_str(getattr(d, "source_document_id", None)),
        confidence=None if conf is None else float(conf),
        **{k: getattr(d, k, None) for k in ("oem", "model", "serial", "category",
                                            "first_seen_at", "last_seen_at")},
    )
