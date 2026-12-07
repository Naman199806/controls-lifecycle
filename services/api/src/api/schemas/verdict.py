from typing import Optional

from pydantic import BaseModel, ConfigDict

from .common import DeviceIn


class CandidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalog_number: str
    series: Optional[str] = None
    firmware: Optional[str] = None
    manufacturer: Optional[str] = None


class VerdictContextIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    controller_firmware: Optional[str] = None


class VerdictRequest(BaseModel):
    installed: DeviceIn
    candidate: CandidateIn
    context: Optional[VerdictContextIn] = None
