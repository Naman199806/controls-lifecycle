from pydantic import BaseModel

from ..reading_choice import ReadingOut
from .common import StoreroomItemModel


class RejectedRowOut(BaseModel):
    row: int
    reason: str


class StoreroomImportResponse(BaseModel):
    readings: list[ReadingOut] = []   # columns that could be read both ways (brief 394)
    items: list[StoreroomItemModel]
    rejected: list[RejectedRowOut]
