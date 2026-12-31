"""Parts made while a line was not read (brief 383). The counted fields beside it keep their meaning."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class PartsStretch(BaseModel):
    start: datetime = Field(description="Reading stopped")
    end: datetime = Field(description="The first reading after")
    good: int
    reject: int
    at_least: bool = Field(description="A counter was reset inside: the parts before it are not known")


class PartsNotReadOut(BaseModel):
    good: int = Field(description="Good parts of the stretches wholly inside this time; not in the counted fields")
    reject: int
    at_least: bool
    stretches: list[PartsStretch] = Field(description="The stretches inside this time, oldest first")
    across: list[PartsStretch] = Field(description="Stretches that cross its edge: their parts are in neither side")
