from typing import Optional

from pydantic import BaseModel


class ControllerOut(BaseModel):
    name: str
    processor_type: Optional[str] = None
    firmware: Optional[str] = None


class DeviceOut(BaseModel):
    name: str
    catalog_number: str
    series: Optional[str] = None
    raw_catalog_number: str
    vendor: str
    firmware: Optional[str] = None
    parent: Optional[str] = None
    slot: Optional[int] = None
    address: Optional[str] = None
    keying: Optional[str] = None
    inhibited: bool = False
    is_controller: bool = False


class IngestResponse(BaseModel):
    source_type: str
    controller: ControllerOut
    devices: list[DeviceOut]
    warnings: list[str]
