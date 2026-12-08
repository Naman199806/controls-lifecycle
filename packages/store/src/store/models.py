"""Plain dataclasses returned by repositories. No SQLAlchemy objects leave the package."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from parser import Device, StoreroomItem


@dataclass(frozen=True)
class Plant:
    id: UUID
    name: str


@dataclass(frozen=True)
class Line:
    id: UUID
    plant_id: UUID
    name: str


@dataclass(frozen=True)
class Machine:
    id: UUID
    line_id: UUID
    name: str
    criticality: int | None = None
    downtime_cost_per_hour: Decimal | None = None
    category: str = "other"          # data/taxonomy/equipment.yml machine category
    oem: str | None = None           # who built the machine, full name ("Atlas Copco")
    model: str | None = None         # the OEM's model; with oem it finds the machine's own catalog part


@dataclass(frozen=True)
class StoredDevice:
    id: UUID
    machine_id: UUID
    device: Device
    source: str
    source_document_id: UUID | None
    confidence: float
    catalog_part_id: UUID | None


@dataclass(frozen=True)
class Storeroom:
    id: UUID
    name: str
    plant_id: UUID | None


@dataclass(frozen=True)
class StoredStoreroomItem:
    id: UUID
    storeroom_id: UUID
    item: StoreroomItem
    match_status: str
    catalog_part_id: UUID | None


@dataclass(frozen=True)
class EvidenceIn:
    kind: str  # image_region | file_line | url | text_span
    locator: dict[str, Any]
    excerpt: str | None = None


@dataclass(frozen=True)
class Evidence:
    id: UUID
    kind: str
    locator: dict[str, Any]
    excerpt: str | None


@dataclass(frozen=True)
class Extraction:
    id: UUID
    source_kind: str
    source_document_id: UUID | None
    target_table: str
    target_id: UUID | None
    payload: dict[str, Any]
    confidence: Decimal
    model: str | None
    status: str
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    created_at: datetime
    evidence: list[Evidence] = field(default_factory=list)
    review_reason: str | None = None
