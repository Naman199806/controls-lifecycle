"""Request/response models for POST /risk/devices."""
from __future__ import annotations

from typing import Literal, Optional

from parser import Device, Match
from pydantic import BaseModel, Field
from rules.risk import MachineRisk, RiskScore

from .common import MAX_DEVICES, DeviceIn


class MatchIn(BaseModel):
    """Storeroom match for one device (as returned by POST /storeroom/match)."""
    match_type: Literal["exact", "series_mismatch", "no_spare"]
    qty_available: int = Field(default=0, ge=0)

    def to_match(self, device: Device) -> Match:
        return Match(device.name, device.catalog_number, device.series, self.match_type,
                     qty_available=self.qty_available)


class RiskItemIn(BaseModel):
    device: DeviceIn
    lifecycle_status: Optional[str] = None
    match: Optional[MatchIn] = None
    criticality: int = Field(default=3, ge=1, le=5)
    downtime_cost_per_hour: Optional[float] = Field(default=None, ge=0)
    firmware_age_years: Optional[float] = Field(default=None, ge=0)


class RiskDevicesRequest(BaseModel):
    items: list[RiskItemIn] = Field(min_length=1, max_length=MAX_DEVICES)


class RiskDevicesResponse(BaseModel):
    scores: list[RiskScore]
    machine: MachineRisk
