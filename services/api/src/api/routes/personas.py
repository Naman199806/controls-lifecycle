"""Personas and line ownership (brief 104).

GET    /me/profile                         my persona (chosen or the default for my tenant role), home line, lines
PUT    /me/profile                         change my persona, home line or "my area" (partial; null clears the home line)
DELETE /me/profile                         back to the default persona
GET    /me/areas                           the lines that offer areas, with my pick on each (brief 346)
PUT    /me/lines                           pick the lines I own (or work on); unconfirmed until an admin confirms
GET    /personas/members                   every member with persona and lines (Settings > Team)
PUT    /personas/members/{user_id}         owner/admin: set someone's persona and/or home line
GET    /lines/{id}/people                  who owns and who works on a line
PUT    /lines/{id}/people/{user_id}        owner/admin: {role: owner|member}
DELETE /lines/{id}/people/{user_id}        owner/admin: take someone off the line

A persona only shapes the app (landing page, sidebar, density); it is not a permission. That is why changing
your own needs only plant:read. Changing other people and line assignments needs plant:write and the owner or
admin tenant role (store.personas checks it; RLS in 0037 checks it again).
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

import store
import store.personas  # noqa: F401  (registers store.personas; store/__init__.py is lead-owned)
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require
from .line_areas import MyAreasOut, mine_of_every_line, pick_my_area

router = APIRouter(tags=["personas"])

Persona = Literal["engineer", "manager", "maintenance", "quality", "controls"]
LineRole = Literal["owner", "member"]
Job = Literal["operator", "technician", "supervisor", "engineer", "manager", "quality", "controls"]
PERSONA_LIST: list[Persona] = ["engineer", "manager", "maintenance"]


class LineAssignmentOut(BaseModel):
    line_id: UUID
    user_id: UUID
    role: LineRole
    created_at: datetime
    confirmed: bool = Field(description="False: the member picked it themselves and no owner/admin confirmed it yet")


class LineRef(BaseModel):
    line_id: UUID
    role: LineRole
    confirmed: bool = True


class MyLinesIn(BaseModel):
    line_ids: list[UUID] = Field(max_length=200)
    role: LineRole = "owner"


class ProfileOut(BaseModel):
    user_id: UUID
    tenant_role: str
    persona: Persona
    persona_source: Literal["chosen", "default"] = Field(description="default: from the tenant role (owner/admin -> "
                                                                     "manager, others -> engineer)")
    home_line_id: Optional[UUID] = Field(description="Chosen home line, else the first line owned, else worked on")
    chosen_home_line_id: Optional[UUID]
    lines: list[LineRef]
    updated_at: Optional[datetime]
    personas: list[Persona] = PERSONA_LIST
    job: Optional[Job] = Field(default=None, description="The job an invite or an admin gave; it decides what the "
                                                         "person may do. None: floor work only")
    operator_home: bool = Field(default=False, description="Home opens on the line, the stop and the handover")


class ProfilePage(BaseModel):
    items: list[ProfileOut]


class ProfileIn(BaseModel):
    persona: Optional[Persona] = None
    home_line_id: Optional[UUID] = None


class MyAreaPick(BaseModel):
    line_id: UUID
    area_id: Optional[str] = Field(default=None, min_length=1, max_length=64, description="null = whole line")


class MyProfileIn(ProfileIn):
    """My own preferences. ``my_area`` (brief 346) is only the default of my own area filter on one line."""
    my_area: Optional[MyAreaPick] = None


class AssignIn(BaseModel):
    role: LineRole = "owner"


class LinePeopleOut(BaseModel):
    items: list[LineAssignmentOut]


def profile_out(p) -> ProfileOut:
    return ProfileOut(user_id=p.user_id, tenant_role=p.tenant_role, persona=p.persona,
                      persona_source=p.persona_source, home_line_id=p.home_line_id,
                      chosen_home_line_id=p.chosen_home_line_id,
                      lines=[LineRef(line_id=a.line_id, role=a.role, confirmed=a.confirmed) for a in p.lines], updated_at=p.updated_at,
                      job=p.job, operator_home=p.operator_home)


def _changes(body: ProfileIn) -> dict:
    """Only the fields the caller sent (so null clears the home line and a missing field keeps it)."""
    sent = body.model_fields_set
    out = {}
    if "persona" in sent and body.persona is not None:
        out["persona"] = body.persona
    if "home_line_id" in sent:
        out["home_line_id"] = body.home_line_id
    return out


@router.get("/me/profile", response_model=ProfileOut)
def my_profile(principal=Depends(require("plant:read"))) -> ProfileOut:
    with tenant_db(principal) as s:
        return profile_out(store.personas.get_profile(s))


@router.put("/me/profile", response_model=ProfileOut)
def set_my_profile(body: MyProfileIn, principal=Depends(require("plant:read"))) -> ProfileOut:
    with tenant_db(principal) as s:
        if body.my_area is not None:
            pick_my_area(s, body.my_area.line_id, body.my_area.area_id)
            if body.model_fields_set == {"my_area"}:         # nothing else to change: the persona stays as it was
                return profile_out(store.personas.get_profile(s))
        return profile_out(store.personas.set_profile(s, s.user_id, **_changes(body)))


@router.delete("/me/profile", response_model=ProfileOut)
def reset_my_profile(principal=Depends(require("plant:read"))) -> ProfileOut:
    with tenant_db(principal) as s:
        return profile_out(store.personas.reset_profile(s, s.user_id))


@router.put("/me/lines", response_model=ProfileOut)
def set_my_lines(body: MyLinesIn, principal=Depends(require("plant:read"))) -> ProfileOut:
    with tenant_db(principal) as s:
        store.personas.set_my_lines(s, body.line_ids, body.role)
        return profile_out(store.personas.get_profile(s))


@router.get("/personas/members", response_model=ProfilePage)
def list_member_profiles(principal=Depends(require("plant:read"))) -> ProfilePage:
    with tenant_db(principal) as s:
        return ProfilePage(items=[profile_out(p) for p in store.personas.list_profiles(s)])


@router.put("/personas/members/{user_id}", response_model=ProfileOut)
def set_member_profile(user_id: UUID, body: ProfileIn, principal=Depends(require("plant:write"))) -> ProfileOut:
    with tenant_db(principal) as s:
        return profile_out(store.personas.set_profile(s, user_id, **_changes(body)))


@router.get("/lines/{line_id}/people", response_model=LinePeopleOut)
def line_people(line_id: UUID, principal=Depends(require("plant:read"))) -> LinePeopleOut:
    with tenant_db(principal) as s:
        return LinePeopleOut(items=[LineAssignmentOut(**a.__dict__) for a in store.personas.list_line_people(s, line_id)])


@router.put("/lines/{line_id}/people/{user_id}", response_model=LineAssignmentOut)
def assign_line(line_id: UUID, user_id: UUID, body: AssignIn,
                principal=Depends(require("plant:write"))) -> LineAssignmentOut:
    with tenant_db(principal) as s:
        return LineAssignmentOut(**store.personas.assign_line(s, line_id, user_id, body.role).__dict__)


@router.delete("/lines/{line_id}/people/{user_id}", status_code=204)
def unassign_line(line_id: UUID, user_id: UUID, principal=Depends(require("plant:write"))) -> Response:
    with tenant_db(principal) as s:
        store.personas.unassign_line(s, line_id, user_id)
    return Response(status_code=204)


# ---- my area (brief 346): only the default of my own area filter ------------------------------------------------

@router.get("/me/areas", response_model=MyAreasOut)
def my_areas(principal=Depends(require("plant:read"))) -> MyAreasOut:
    with tenant_db(principal) as s:
        return mine_of_every_line(s)
