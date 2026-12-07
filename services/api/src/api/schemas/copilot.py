from typing import Literal

from pydantic import BaseModel, Field

from .common import MAX_DEVICES, MAX_ITEMS, DeviceIn, StoreroomItemModel


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=10000)


class CopilotRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    devices: list[DeviceIn] = Field(max_length=MAX_DEVICES)
    items: list[StoreroomItemModel] = Field(default_factory=list, max_length=MAX_ITEMS)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=50)


class CopilotResponse(BaseModel):
    text: str
    citations: list[str]
    tool_calls_made: list[str]
