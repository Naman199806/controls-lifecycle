"""What of a window was not read (brief 358), as every page that shows numbers from it says it."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class NotReadGap(BaseModel):
    start: datetime
    end: datetime
    reason: str


class NotReadOut(BaseModel):
    gaps: list[NotReadGap] = Field(description="Stretches nothing could be read for, oldest first, cut to the window")
    machines: list[str] = Field(description="The machines the unread source feeds; the numbers are from the rest")
