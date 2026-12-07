"""Schemas for persistent plants and lines (api-contract-v3)."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class PlantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    site_code: Optional[str] = Field(default=None, max_length=64)


class PlantOut(BaseModel):
    id: str
    name: str
    site_code: Optional[str] = None
    created_at: Optional[datetime] = None


class PlantPage(BaseModel):
    items: list[PlantOut]
    next_cursor: Optional[str] = None


class LineCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class LineOut(BaseModel):
    id: str
    plant_id: str
    name: str


class LinePage(BaseModel):
    items: list[LineOut]
    next_cursor: Optional[str] = None


def plant_out(p) -> PlantOut:
    return PlantOut(
        id=str(p.id),
        name=p.name,
        site_code=getattr(p, "site_code", None),
        created_at=getattr(p, "created_at", None),
    )


def line_out(line) -> LineOut:
    return LineOut(id=str(line.id), plant_id=str(line.plant_id), name=line.name)
