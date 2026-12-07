from typing import Literal, Optional

from pydantic import BaseModel, Field

from .common import MAX_DEVICES, MAX_ITEMS, DeviceIn, StoreroomItemModel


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
