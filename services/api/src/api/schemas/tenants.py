"""Request/response models for tenants, members and invites (brief 40)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class TenantOut(BaseModel):
    id: str
    name: str
    role: Literal["owner", "admin", "member"]


class TenantList(BaseModel):
    items: list[TenantOut]


class MemberOut(BaseModel):
    user_id: str
    role: Literal["owner", "admin", "member"]


class MemberPage(BaseModel):
    items: list[MemberOut]
    next_cursor: str | None = None


class InviteCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: Literal["admin", "member"] = "member"


class InviteOut(BaseModel):
    id: str
    tenant_id: str
    email: str
    role: Literal["admin", "member"]
    expires_at: datetime


class InviteCreated(BaseModel):
    token: str = Field(description="The invite token. Shown once; only its hash is stored.")
    invite: InviteOut


class ActiveTenant(BaseModel):
    tenant_id: str
    role: Literal["owner", "admin", "member"]
    source: Literal["jwt", "header"]


__all__ = ["ActiveTenant", "InviteCreate", "InviteCreated", "InviteOut", "MemberOut", "MemberPage",
           "TenantCreate", "TenantList", "TenantOut"]
