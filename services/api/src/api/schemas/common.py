"""Models shared by several resources."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Optional

from parser import Device, StoreroomItem
from pydantic import BaseModel, field_validator

MAX_DEVICES = 5000
MAX_ITEMS = 20000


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
