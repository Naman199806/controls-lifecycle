"""Schemas for persistent storerooms (api-contract-v3)."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from .storeroom import RejectedRowOut


class StoreroomCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class StoreroomOut(BaseModel):
    id: str
    plant_id: Optional[str] = None
    name: str


class StoreroomPage(BaseModel):
    items: list[StoreroomOut]
    next_cursor: Optional[str] = None


class StoreroomItemsWritten(BaseModel):
    items_written: int
    rejected: list[RejectedRowOut]


def storeroom_out(r) -> StoreroomOut:
    pid = getattr(r, "plant_id", None)
    return StoreroomOut(id=str(r.id), plant_id=str(pid) if pid else None, name=r.name)
