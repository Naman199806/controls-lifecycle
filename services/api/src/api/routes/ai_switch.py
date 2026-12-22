"""The company "AI off" switch (brief 321).

GET /settings/ai   every signed-in member: is AI off for the company, and since when
PUT /settings/ai   owner/admin, signed in (not an API key): {ai_off}. Audited. Takes effect on the next request.

While it is off no AI route or worker job sends anything to a model provider (``ai.core.switch``); results that come
from fixed rules keep working.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from ..core import get_request_id
from ..core.auth import Principal
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["settings"])


class AiSettingOut(BaseModel):
    ai_off: bool
    updated_by: Optional[UUID] = None
    updated_at: Optional[datetime] = None


class AiSettingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ai_off: bool


def _out(v) -> AiSettingOut:
    return AiSettingOut(ai_off=v.ai_off, updated_by=v.updated_by, updated_at=v.updated_at)


@router.get("/settings/ai", response_model=AiSettingOut)
def get_ai_setting(principal: Principal = Depends(require("plant:read"))) -> AiSettingOut:
    from store import ai_switch

    with tenant_db(principal) as s:
        return _out(ai_switch.get(s))


@router.put("/settings/ai", response_model=AiSettingOut)
def put_ai_setting(body: AiSettingIn, principal: Principal = Depends(require("plant:write"))) -> AiSettingOut:
    from store import ai_switch

    if principal.kind != "user":
        raise HTTPException(403, "AI is switched by a signed-in admin, not by an API key")
    with tenant_db(principal) as s:
        return _out(ai_switch.put(s, body.ai_off, request_id=get_request_id()))
