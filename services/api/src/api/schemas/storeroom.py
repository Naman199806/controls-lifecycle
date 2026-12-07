from pydantic import BaseModel

from .common import StoreroomItemModel


class RejectedRowOut(BaseModel):
    row: int
    reason: str


class StoreroomImportResponse(BaseModel):
    items: list[StoreroomItemModel]
    rejected: list[RejectedRowOut]
