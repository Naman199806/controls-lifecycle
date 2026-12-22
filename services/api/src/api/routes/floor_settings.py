"""Floor settings follow the person (brief 319).

GET /me/floor-settings   my language, glove mode and glare mode (null: never chosen) and my company's default language
PUT /me/floor-settings   change any of them (my own row only); what is left out or null stays as it is

Display only, so plant:read is enough to set your own, like your sidebar. Nothing here touches a PLC, MES or CMMS.
"""
from __future__ import annotations

from typing import Literal, Optional

import store.floor_settings as settings
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StrictBool

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["floor-settings"])
Locale = Literal["en", "es"]


class FloorSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locale: Optional[Locale] = None
    glove: Optional[StrictBool] = None
    glare: Optional[StrictBool] = None


class FloorSettingsOut(BaseModel):
    locale: Optional[Locale]
    glove: Optional[bool]
    glare: Optional[bool]
    default_locale: Locale


def _out(f: settings.FloorSettings) -> FloorSettingsOut:
    return FloorSettingsOut(locale=f.locale, glove=f.glove, glare=f.glare, default_locale=f.default_locale)


@router.get("/me/floor-settings", response_model=FloorSettingsOut)
def my_floor_settings(principal=Depends(require("plant:read"))) -> FloorSettingsOut:
    with tenant_db(principal) as s:
        return _out(settings.get(s))


@router.put("/me/floor-settings", response_model=FloorSettingsOut)
def save_my_floor_settings(body: FloorSettingsIn, principal=Depends(require("plant:read"))) -> FloorSettingsOut:
    with tenant_db(principal) as s:
        return _out(settings.save(s, body.model_dump()))
