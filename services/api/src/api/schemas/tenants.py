"""Request/response models for tenants, members and invites (brief 40)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Job = Literal["operator", "technician", "supervisor", "engineer", "manager", "quality", "controls"]
TenantRole = Literal["owner", "admin", "member", "viewer"]


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class TenantOut(BaseModel):
    id: str
    name: str
    role: TenantRole
    job: Job | None = Field(default=None, description="Set when an invite with a job was just accepted")
    line_id: str | None = None


class TenantList(BaseModel):
    items: list[TenantOut]


class MemberOut(BaseModel):
    user_id: str
    role: TenantRole
    name: str | None = Field(default=None, description="Null when the person has given no name")
    email: str | None = Field(default=None, description="Only for owners and admins, and your own")
    job: Job | None = None
    line_id: str | None = None


class MemberPatch(BaseModel):
    job: Job | None = None
    line_id: str | None = Field(default=None, pattern=r"^[0-9a-fA-F-]{36}$")
    name: str | None = Field(default=None, min_length=1, max_length=120)


class InviteAcceptIn(BaseModel):
    name: str | None = Field(default=None, max_length=120, description="The name colleagues will see")


class MemberPage(BaseModel):
    items: list[MemberOut]
    next_cursor: str | None = None


class InviteCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: Literal["admin", "member"] = "member"
    job: Job | None = None
    line_id: str | None = Field(default=None, pattern=r"^[0-9a-fA-F-]{36}$")


class InviteOut(BaseModel):
    id: str
    tenant_id: str
    email: str
    role: Literal["admin", "member"]
    expires_at: datetime
    job: Job | None = None
    line_id: str | None = None


class InvitePage(BaseModel):
    items: list[InviteOut]
    next_cursor: str | None = None


class InviteCreated(BaseModel):
    token: str = Field(description="The invite token. Shown once; only its hash is stored.")
    invite: InviteOut


class ActiveTenant(BaseModel):
    tenant_id: str
    role: TenantRole
    source: Literal["jwt", "header"]


__all__ = ["ActiveTenant", "InviteAcceptIn", "InviteCreate", "InviteCreated", "InviteOut", "InvitePage", "MemberOut",
           "MemberPage", "MemberPatch", "TenantCreate", "TenantList", "TenantOut"]
