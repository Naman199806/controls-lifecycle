"""How long tag readings are kept (brief 293): raw 30 days, minute data 13 months, hourly kept, per tenant.

GET  /settings/data-retention   the tenant's settings and the plain-words lines the IT pages show
PUT  /settings/data-retention   change them (limits in store.timeseries.settings; shorter is always allowed)
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["settings"])


class RetentionLine(BaseModel):
    data: str
    kept: str
    detail: str


class RetentionOut(BaseModel):
    raw_days: int
    minute_days: int
    hour_days: Optional[int]
    is_default: bool
    lines: list[RetentionLine]


class RetentionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_days: int = Field(default=30, ge=1, le=60)
    minute_days: int = Field(default=395, ge=30, le=800)
    hour_days: Optional[int] = Field(default=None, ge=395, le=3650)      # null: hourly data is kept


def _out(s) -> RetentionOut:
    from store import timeseries as ts

    r = ts.get_retention(s)
    return RetentionOut(raw_days=r.raw_days, minute_days=r.minute_days, hour_days=r.hour_days, is_default=r.is_default,
                        lines=[RetentionLine(**x) for x in ts.trust_summary(s)])


@router.get("/settings/data-retention", response_model=RetentionOut)
async def get_retention(principal=Depends(require("plant:read"))) -> RetentionOut:
    def work() -> RetentionOut:
        with tenant_db(principal) as s:
            return _out(s)
    return await run_in_threadpool(work)


@router.put("/settings/data-retention", response_model=RetentionOut)
async def put_retention(body: RetentionIn, principal=Depends(require("plant:write"))) -> RetentionOut:
    def work() -> RetentionOut:
        from store import timeseries as ts

        with tenant_db(principal) as s:
            ts.set_retention(s, raw_days=body.raw_days, minute_days=body.minute_days, hour_days=body.hour_days)
            return _out(s)
    return await run_in_threadpool(work)
