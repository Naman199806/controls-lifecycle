"""Line members (brief 128): who may read a line's main, line main for one machine, and the bots' answer sources.

Members (any signed-in member lists; owners, admins and the line's owners change)
GET    /lines/{id}/members              who is on the line (role, contractor end date), who lapses soon, the setting
POST   /lines/{id}/members              add a person with a role; a contractor needs an end date
PATCH  /line-members/{id}               change role / end date / name (extending a contractor restores access)
DELETE /line-members/{id}               remove from the line

The setting (owners and admins change it)
GET    /line-access                     "everyone in the plant can read every line" (default on)
PUT    /line-access
GET    /lines/{id}/access/me            can I read this line's main, my role and end date

Line main on the floor and the machine page
GET    /machines/{id}/line-main         released items for this machine (its own, then line-wide), then my own drafts
                                        labelled "draft". Same order the troubleshoot AI and the Teams/Slack bot use.

A contractor past their end date reads nothing, even while the setting is on; the database decides (RLS), so
nothing has to run at midnight. Read-only toward plant systems.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["line-members"])

LineMemberRole = Literal["owner", "engineer", "maintenance", "operator", "viewer", "contractor"]
MAX_TEXT = 4000      # characters of a line main item sent to a phone or a bot per item


class LineMemberOut(BaseModel):
    id: UUID
    line_id: UUID
    user_id: UUID
    role: LineMemberRole
    display_name: str
    until: Optional[date]
    active: bool
    expired: bool
    created_at: datetime


class LineMemberIn(BaseModel):
    user_id: UUID
    role: LineMemberRole
    display_name: str = Field(min_length=1, max_length=120)
    until: Optional[date] = Field(None, description="Required for contractors: the last day they may read the line")


class LineMemberPatch(BaseModel):
    role: Optional[LineMemberRole] = None
    display_name: Optional[str] = Field(None, min_length=1, max_length=120)
    until: Optional[date] = None
    clear_until: bool = Field(False, description="Remove the end date (not for contractors)")


class LineMembersOut(BaseModel):
    line_id: UUID
    members: list[LineMemberOut]
    expiring_soon: list[LineMemberOut]
    everyone_reads_every_line: bool
    can_manage: bool
    roles: list[LineMemberRole]


class LineAccessOut(BaseModel):
    everyone_reads_every_line: bool
    updated_at: Optional[datetime] = None


class LineAccessIn(BaseModel):
    everyone_reads_every_line: bool


class LineMyAccessOut(BaseModel):
    can_read: bool
    role: Optional[LineMemberRole]
    until: Optional[date]
    expired: bool


class LineMainSourceOut(BaseModel):
    label: Literal["line main", "draft"]
    title: str
    text: Optional[str]
    kind: str
    revision: Optional[str]
    library_item_id: Optional[UUID]
    workspace_item_id: Optional[UUID]


class LineMainForMachineOut(BaseModel):
    machine_id: UUID
    items: list[LineMainSourceOut]
    note: str = "Line main is the line's official content. A draft is yours only and is never used by anyone else."


def member_out(m: Any) -> LineMemberOut:
    return LineMemberOut(id=m.id, line_id=m.line_id, user_id=m.user_id, role=m.role, display_name=m.display_name,
                         until=m.until, active=m.active, expired=m.expired, created_at=m.created_at)


def source_out(a: Any) -> LineMainSourceOut:
    text = (a.text or "")
    return LineMainSourceOut(label=a.label, title=a.title, text=text[:MAX_TEXT] if text else None, kind=a.kind,
                             revision=a.revision_label, library_item_id=a.library_item_id,
                             workspace_item_id=a.workspace_item_id)


def line_sources_for_machine(s: Any, machine_id: UUID, *, include_drafts: bool = True) -> list[Any]:
    """``ai.features.troubleshoot.LineSource`` list for one machine, in answer-source order (line main, then the
    asker's own drafts). ``ai`` itself never imports the store. A bot that answers a whole channel passes
    ``include_drafts=False``: it can't know which person is asking, so it never reads anyone's draft."""
    from ai.features.troubleshoot import LineSource
    from store import line_members as lm

    out = []
    for a in lm.card_sources(s, machine_id):
        if a.label == "draft" and not include_drafts:
            continue
        out.append(LineSource(label=a.label, id=str(a.library_item_id or a.workspace_item_id), title=a.title,
                              text=a.text, kind=a.kind, revision_label=a.revision_label))
    return out


# ---- members -------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/members", response_model=LineMembersOut)
def list_members(line_id: UUID, principal=Depends(require("plant:read"))) -> LineMembersOut:
    from store import line_members as lm
    with tenant_db(principal) as s:
        got = lm.list_for_line(s, line_id)
        soon = lm.expiring(s, line_id, within_days=14)
        access = lm.get_access(s)
        can_manage = bool(s.conn.execute(__import__("sqlalchemy").text("select line_can_manage(:t, :l)"),
                                         {"t": s.tenant_id, "l": line_id}).scalar())
    return LineMembersOut(line_id=line_id, members=[member_out(m) for m in got],
                          expiring_soon=[member_out(m) for m in soon],
                          everyone_reads_every_line=access.everyone_reads_every_line, can_manage=can_manage,
                          roles=list(lm.ROLES))


@router.post("/lines/{line_id}/members", response_model=LineMemberOut, status_code=201)
def add_member(line_id: UUID, body: LineMemberIn, principal=Depends(require("plant:write"))) -> LineMemberOut:
    from store import line_members as lm
    with tenant_db(principal) as s:
        return member_out(lm.add(s, line_id, body.user_id, body.role, body.display_name, until=body.until))


@router.patch("/line-members/{member_id}", response_model=LineMemberOut)
def update_member(member_id: UUID, body: LineMemberPatch, principal=Depends(require("plant:write"))) -> LineMemberOut:
    from store import line_members as lm
    kw: dict[str, Any] = {"role": body.role, "display_name": body.display_name}
    if body.clear_until:
        kw["until"] = None
    elif body.until is not None:
        kw["until"] = body.until
    with tenant_db(principal) as s:
        return member_out(lm.update(s, member_id, **kw))


@router.delete("/line-members/{member_id}", status_code=204)
def remove_member(member_id: UUID, principal=Depends(require("plant:write"))) -> Response:
    from store import line_members as lm
    with tenant_db(principal) as s:
        lm.remove(s, member_id)
    return Response(status_code=204)


# ---- the setting and my access ---------------------------------------------------------------------

@router.get("/line-access", response_model=LineAccessOut)
def get_line_access(principal=Depends(require("plant:read"))) -> LineAccessOut:
    from store import line_members as lm
    with tenant_db(principal) as s:
        a = lm.get_access(s)
    return LineAccessOut(everyone_reads_every_line=a.everyone_reads_every_line, updated_at=a.updated_at)


@router.put("/line-access", response_model=LineAccessOut)
def set_line_access(body: LineAccessIn, principal=Depends(require("plant:write"))) -> LineAccessOut:
    from store import line_members as lm
    with tenant_db(principal) as s:
        a = lm.set_access(s, body.everyone_reads_every_line)
    return LineAccessOut(everyone_reads_every_line=a.everyone_reads_every_line, updated_at=a.updated_at)


@router.get("/lines/{line_id}/access/me", response_model=LineMyAccessOut)
def my_line_access(line_id: UUID, principal=Depends(require("plant:read"))) -> LineMyAccessOut:
    from store import line_members as lm
    with tenant_db(principal) as s:
        can = lm.can_read_line(s, line_id)
        mine = lm.my_role(s, line_id)
    return LineMyAccessOut(can_read=can, role=mine.role if mine else None, until=mine.until if mine else None,
                           expired=bool(mine and mine.expired))


# ---- line main for a machine ----------------------------------------------------------------------

@router.get("/machines/{machine_id}/line-main", response_model=LineMainForMachineOut)
def machine_line_main(machine_id: UUID, principal=Depends(require("plant:read"))) -> LineMainForMachineOut:
    from store import line_members as lm
    if not principal.user_id:
        raise HTTPException(403, "A signed-in person is needed to read line main")
    with tenant_db(principal) as s:
        got = lm.card_sources(s, machine_id)
    return LineMainForMachineOut(machine_id=machine_id, items=[source_out(a) for a in got])
