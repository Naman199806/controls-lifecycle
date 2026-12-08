"""Schemas for persistent machines and their devices (api-contract-v3)."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from .ingest import DeviceOut


class MachineCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    criticality: Optional[int] = Field(default=None, ge=1, le=5)
    downtime_cost_per_hour: Optional[float] = Field(default=None, ge=0)
    category: Optional[str] = Field(default=None, max_length=40, description="data/taxonomy/equipment.yml machine category")


class MachineOut(BaseModel):
    id: str
    line_id: str
    name: str
    criticality: Optional[int] = None
    downtime_cost_per_hour: Optional[float] = None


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
