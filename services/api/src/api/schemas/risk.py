"""Request/response models for POST /risk/devices and the persisted machine risk routes."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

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


# ---- persisted risk per machine (brief 57) -------------------------------------------------

class RiskRefreshIn(BaseModel):
    """Optional body of POST /machines/{id}/risk/refresh."""
    storeroom_ids: Optional[list[UUID]] = Field(
        default=None, max_length=20,
        description="Storerooms whose stock counts as spares (same plant). Default: every storeroom of the "
                    "machine's plant.")


class DeviceRiskOut(RiskScore):
    device_id: UUID
    lifecycle_status: str = Field(description="Confirmed lifecycle status used; unknown when none is recorded")
    lifecycle_source_url: Optional[str] = Field(default=None, description="Source of that lifecycle record")
    failures: int = Field(default=0, ge=0, description="Failure work orders in the window")
    failure_downtime_minutes: int = Field(default=0, ge=0)


class KeyPartOut(BaseModel):
    """A key spare part of a whole machine (a confirmed row of its OEM manual)."""
    catalog_part_id: UUID
    manufacturer: Optional[str] = None
    catalog_number: str
    series: Optional[str] = None
    description: Optional[str] = None
    lifecycle_status: str = Field(description="Confirmed lifecycle status; unknown when none is recorded")
    lifecycle_source_url: Optional[str] = None
    qty_on_shelf: int = Field(default=0, ge=0, description="Usable count in the machine's plant storerooms")


class EquipmentRiskOut(RiskScore):
    """Risk of the whole machine as one unit (rules.score_equipment): its own lifecycle, key spare parts,
    failure history and criticality. ``device_name`` is the machine name, ``catalog_number`` its model."""
    category: str
    oem: Optional[str] = None
    model: Optional[str] = None
    catalog_part_id: Optional[UUID] = Field(default=None, description="The machine model's `equipment` catalog part")
    lifecycle_status: str = Field(description="Confirmed lifecycle status of the model; unknown when none is recorded")
    lifecycle_source_url: Optional[str] = None
    key_parts: list[KeyPartOut] = Field(default_factory=list)
    failures: int = Field(default=0, ge=0, description="Failure work orders of the machine in the window")
    failure_downtime_minutes: int = Field(default=0, ge=0)


class MachineRiskOut(BaseModel):
    """Latest saved risk scores of one machine. A planning signal; never says a part is safe to install."""
    machine_id: UUID
    computed_at: Optional[datetime] = Field(description="When these scores were saved; null if never refreshed")
    as_of: Optional[datetime] = Field(default=None, description="End of the failure-history window")
    failure_window_months: Optional[int] = None
    weights_version: Optional[str] = None
    spares_checked: bool = Field(default=False, description="False when no storeroom was available to check")
    storeroom_ids: list[UUID] = Field(default_factory=list)
    machine: Optional[MachineRisk] = Field(default=None, description="Roll-up of the device (part) scores")
    equipment: Optional[EquipmentRiskOut] = Field(
        default=None, description="The whole machine's own score; null for a PLC cell or uncategorized "
                                  "machine without a model, or when saved before brief 70")
    scores: list[DeviceRiskOut] = Field(default_factory=list, description="Highest score first")
