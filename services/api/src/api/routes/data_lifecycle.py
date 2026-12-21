"""How long a company's photos and audit log are kept (brief 303). Readings are GET/PUT /settings/data-retention.

GET  /settings/record-retention   every signed-in member: the two settings and the plain-words lines
PUT  /settings/record-retention   owner/admin: {audit_days (365 or more), photo_days (null keeps them)}
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..core.auth import Principal
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["settings"])


class RecordLine(BaseModel):
    data: str
    kept: str
    detail: str


class RecordRetentionOut(BaseModel):
    audit_days: int
    photo_days: Optional[int]
    lines: list[RecordLine]


class RecordRetentionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audit_days: int = Field(ge=365, le=36500)
    photo_days: Optional[int] = Field(default=None, ge=30, le=3650)


def _out(r) -> RecordRetentionOut:
    from store import tenant_delete

    return RecordRetentionOut(audit_days=r.audit_days, photo_days=r.photo_days,
                              lines=[RecordLine(**x) for x in tenant_delete.record_lines(r)])


@router.get("/settings/record-retention", response_model=RecordRetentionOut)
def get_record_retention(principal: Principal = Depends(require("plant:read"))) -> RecordRetentionOut:
    from store import tenant_delete

    with tenant_db(principal) as s:
        return _out(tenant_delete.get_record_retention(s))


@router.put("/settings/record-retention", response_model=RecordRetentionOut)
def put_record_retention(body: RecordRetentionIn,
                         principal: Principal = Depends(require("plant:write"))) -> RecordRetentionOut:
    from store import tenant_delete

    if principal.kind != "user":
        raise HTTPException(403, "Retention is set by a signed-in admin, not by an API key")
    with tenant_db(principal) as s:
        return _out(tenant_delete.put_record_retention(s, audit_days=body.audit_days, photo_days=body.photo_days))
