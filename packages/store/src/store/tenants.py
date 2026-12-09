"""Tenants, memberships and invites (brief 40).

All writes run in a ServiceSession (service_role bypasses RLS), so every function here checks
the caller's role itself before changing anything. Roles: owner, admin, member. Only owner and
admin manage members; the last owner of a tenant can never be removed.

Invite tokens are shown once; only their sha256 hash is stored. Invites expire after 7 days.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from ._sql import execute, one_or_none, paged_by_id, rows
from .errors import StoreError, StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import ServiceSession

ROLES = ("owner", "admin", "member")
MANAGER_ROLES = ("owner", "admin")
INVITE_ROLES = ("admin", "member")
INVITE_TTL = timedelta(days=7)
TOKEN_PREFIX = "inv_"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TenantForbidden(StoreError, PermissionError):
    """The caller's role in the tenant does not allow this action (or they are not a member)."""

    code = "STORE_FORBIDDEN"


class HandoverRequiredError(StoreInvalidTransition):
    """The member still owns line work (brief 121): hand it over at /workspace/handover first."""

    code = "LINE_HUB_HANDOVER_REQUIRED"


class LastOwnerError(StoreInvalidTransition):
    """Removing this member would leave the tenant without an owner."""

    code = "STORE_LAST_OWNER"


@dataclass(frozen=True)
class Tenant:
    id: UUID
    name: str


@dataclass(frozen=True)
class Membership:
    tenant_id: UUID
    tenant_name: str
    role: str


@dataclass(frozen=True)
class Member:
    user_id: UUID
    role: str


@dataclass(frozen=True)
class Invite:
    id: UUID
    tenant_id: UUID
    email: str
    role: str
    expires_at: datetime


# ---- pure rules (unit tested without a database) ----

def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def invite_expiry(now: datetime) -> datetime:
    return now + INVITE_TTL


def can_manage(role: str | None) -> bool:
    return role in MANAGER_ROLES


def validate_name(name: str) -> str:
    n = (name or "").strip()
    if not 1 <= len(n) <= 200:
        raise StoreInvalidInput("Tenant name must be 1-200 characters")
    return n


def validate_invite(email: str, role: str) -> tuple[str, str]:
    e = (email or "").strip().lower()
    if len(e) > 320 or not _EMAIL.match(e):
        raise StoreInvalidInput("Invalid email address")
    if role not in INVITE_ROLES:
        raise StoreInvalidInput(f"Invite role must be one of {', '.join(INVITE_ROLES)}")
    return e, role


def check_removal(actor_role: str | None, target_role: str | None, *, owner_count: int,
                  self_removal: bool) -> None:
    """Raise unless ``actor`` may remove ``target``. Members may only remove themselves."""
    if actor_role is None:
        raise TenantForbidden("Not a member of this tenant")
    if target_role is None:
        raise StoreNotFound("Member not found")
    if not self_removal:
        if not can_manage(actor_role):
            raise TenantForbidden("Only owners and admins manage members")
        if target_role == "owner" and actor_role != "owner":
            raise TenantForbidden("Only an owner can remove an owner")
    if target_role == "owner" and owner_count <= 1:
        raise LastOwnerError("A tenant must keep at least one owner")


# ---- database operations (ServiceSession) ----

def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def create(s: ServiceSession, name: str, owner_user_id: UUID | str, *,
           tenant_id: UUID | str | None = None) -> Tenant:
    """Create a tenant and make ``owner_user_id`` its owner. Idempotent when ``tenant_id`` is given."""
    n = validate_name(name)
    if tenant_id is None:
        r = one_or_none(s, "insert into tenant (name) values (:n) returning id, name", n=n)
    else:
        execute(s, "insert into tenant (id, name) values (:i, :n) on conflict (id) do nothing",
                i=UUID(str(tenant_id)), n=n)
        r = one_or_none(s, "select id, name from tenant where id = :i", i=UUID(str(tenant_id)))
    execute(s, "insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner') "
               "on conflict (tenant_id, user_id) do nothing", t=r.id, u=UUID(str(owner_user_id)))
    return Tenant(id=r.id, name=r.name)


def list_for_user(s: ServiceSession, user_id: UUID | str) -> list[Membership]:
    """Every tenant the user belongs to (bounded: a user has few memberships)."""
    got = rows(s, "select m.tenant_id, t.name, m.role from tenant_member m join tenant t on t.id = m.tenant_id "
                  "where m.user_id = :u order by t.name, m.tenant_id limit 500", u=UUID(str(user_id)))
    return [Membership(tenant_id=r.tenant_id, tenant_name=r.name, role=r.role) for r in got]


def get_role(s: ServiceSession, tenant_id: UUID | str, user_id: UUID | str) -> str | None:
    r = one_or_none(s, "select role from tenant_member where tenant_id = :t and user_id = :u",
                    t=UUID(str(tenant_id)), u=UUID(str(user_id)))
    return r.role if r else None


def _require_member(s: ServiceSession, tenant_id: UUID | str, user_id: UUID | str) -> str:
    role = get_role(s, tenant_id, user_id)
    if role is None:
        raise TenantForbidden("Not a member of this tenant")
    return role


def list_members(s: ServiceSession, tenant_id: UUID | str, actor: UUID | str,
                 cursor: str | None = None, limit: int | None = None) -> Page[Member]:
    _require_member(s, tenant_id, actor)
    return paged_by_id(
        s, "tenant_member",
        "select * from (select user_id as id, role from tenant_member where tenant_id = :t) m",
        [], {"t": UUID(str(tenant_id))}, cursor, limit,
        lambda r: Member(user_id=r.id, role=r.role))


def create_invite(s: ServiceSession, tenant_id: UUID | str, actor: UUID | str, email: str, role: str,
                  *, now: datetime | None = None) -> tuple[Invite, str]:
    """Owner/admin invites ``email`` with ``role``. Returns (invite, plaintext token shown once)."""
    if not can_manage(_require_member(s, tenant_id, actor)):
        raise TenantForbidden("Only owners and admins invite members")
    e, rl = validate_invite(email, role)
    token = new_token()
    r = one_or_none(
        s, "insert into tenant_invite (tenant_id, email, role, token_hash, invited_by, created_at, expires_at) "
           "values (:t, :e, :r, :h, :a, :c, :x) returning id, tenant_id, email, role, expires_at",
        t=UUID(str(tenant_id)), e=e, r=rl, h=hash_token(token), a=UUID(str(actor)),
        c=_now(now), x=invite_expiry(_now(now)))
    return Invite(id=r.id, tenant_id=r.tenant_id, email=r.email, role=r.role, expires_at=r.expires_at), token


def accept_invite(s: ServiceSession, token: str, user_id: UUID | str, *,
                  now: datetime | None = None) -> Membership:
    """Join the invite's tenant. Unknown, expired or used tokens are all StoreNotFound (no oracle)."""
    r = one_or_none(
        s, "update tenant_invite set accepted_at = :n, accepted_by = :u "
           "where token_hash = :h and accepted_at is null and expires_at > :n "
           "returning tenant_id, role",
        h=hash_token(token or ""), u=UUID(str(user_id)), n=_now(now))
    if r is None:
        raise StoreNotFound("Invite not found or expired")
    execute(s, "insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r) "
               "on conflict (tenant_id, user_id) do nothing", t=r.tenant_id, u=UUID(str(user_id)), r=r.role)
    m = one_or_none(s, "select m.tenant_id, t.name, m.role from tenant_member m join tenant t on t.id = m.tenant_id "
                       "where m.tenant_id = :t and m.user_id = :u", t=r.tenant_id, u=UUID(str(user_id)))
    return Membership(tenant_id=m.tenant_id, tenant_name=m.name, role=m.role)


def remove_member(s: ServiceSession, tenant_id: UUID | str, actor: UUID | str, user_id: UUID | str) -> None:
    t, a, u = UUID(str(tenant_id)), UUID(str(actor)), UUID(str(user_id))
    # Lock the tenant's owner rows so two concurrent removals cannot both pass the last-owner check.
    owners = rows(s, "select user_id from tenant_member where tenant_id = :t and role = 'owner' for update", t=t)
    check_removal(get_role(s, t, a), get_role(s, t, u), owner_count=len(owners), self_removal=(a == u))
    try:
        execute(s, "delete from tenant_member where tenant_id = :t and user_id = :u", t=t, u=u)
    except Exception as e:  # the 0053 trigger blocks removal while line work is unhanded
        if "LINE_HUB_HANDOVER_REQUIRED" in str(e):
            raise HandoverRequiredError(
                "LINE_HUB_HANDOVER_REQUIRED: hand over this person's line work at /workspace/handover first") from e
        raise
