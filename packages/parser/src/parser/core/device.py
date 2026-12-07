"""Shared device record every parser returns."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional


@dataclass
class Device:
    name: str
    catalog_number: str          # normalized base number, e.g. "1756-L61"
    series: Optional[str]        # e.g. "B" from "1756-L61/B"
    raw_catalog_number: str      # as written in the file
    vendor: str                  # "Rockwell Automation" or the vendor id
    firmware: Optional[str]      # "20.11"
    parent: Optional[str]        # parent module name
    slot: Optional[int]          # backplane slot, when the module sits in a chassis
    address: Optional[str]       # IP address or network node, when present
    keying: Optional[str]        # electronic keying state
    inhibited: bool = False
    is_controller: bool = False

    def to_dict(self) -> dict:
        return asdict(self)
