"""Tenants, memberships and invites (brief 40).

All writes run in a ServiceSession (service_role bypasses RLS), so every function here checks
the caller's role itself before changing anything. Roles: owner, admin, member. Only owner and
admin manage members; the last owner of a tenant can never be removed.

Invite tokens are shown once; only their sha256 hash is stored. Invites expire after 7 days.

Brief 330: an invite may carry a job and a line, applied when it is accepted. Members see names; only owners and
admins see other people's email addresses.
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


JOBS = ("operator", "technician", "supervisor", "engineer", "manager", "quality", "controls")


@dataclass(frozen=True)
class JobSetup:
    label: str
    persona: str                 # store.personas: what Home and the sidebar open on
    line_owner_role: str         # line_owner: "owner" runs the line, "member" works on it
    line_member_role: str        # line_member: what they are on the line's list
    permission_role: str         # store.permissions: what they may do (brief 335). Never taken from the chosen view


_JOB_SETUP = {
    "operator": JobSetup("Operator", "maintenance", "member", "operator", "operator"),
    "technician": JobSetup("Technician", "maintenance", "member", "maintenance", "maintenance"),
    "supervisor": JobSetup("Supervisor", "engineer", "owner", "engineer", "line_owner"),
    "engineer": JobSetup("Engineer", "engineer", "owner", "engineer", "line_owner"),
    "manager": JobSetup("Manager", "manager", "member", "engineer", "manager"),
    "quality": JobSetup("Quality", "quality", "member", "engineer", "quality"),
    "controls": JobSetup("Controls", "controls", "member", "engineer", "controls"),
}


def job_setup(job: str) -> JobSetup:
    if job not in _JOB_SETUP:
        raise StoreInvalidInput(f"Job must be one of {', '.join(JOBS)}", details={"field": "job", "allowed": list(JOBS)})
    return _JOB_SETUP[job]


def clean_name(name: str | None) -> str | None:
    return " ".join((name or "").split())[:120] or None


def visible_contact(name: str | None, email: str | None, *, manager: bool) -> tuple[str | None, str | None]:
    """What the caller may see of someone else. A "name" that is really an address is an address."""
    if manager:
        return name, email
    return (None if name and "@" in name else name), None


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
    job: str | None = None
    line_id: UUID | None = None


@dataclass(frozen=True)
class Member:
    user_id: UUID
    role: str
    name: str | None = None
    email: str | None = None
    job: str | None = None
    line_id: UUID | None = None


@dataclass(frozen=True)
class Invite:
    id: UUID
    tenant_id: UUID
    email: str
    role: str
    expires_at: datetime
    job: str | None = None
    line_id: UUID | None = None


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
    mine = can_manage(_require_member(s, tenant_id, actor))
    me = UUID(str(actor))

    def member(r) -> Member:
        name, email = visible_contact(r.name, r.email, manager=mine or r.id == me)
        return Member(user_id=r.id, role=r.role, name=name, email=email, job=r.job, line_id=r.home_line_id)

    return paged_by_id(
        s, "tenant_member",
        "select * from (select c.user_id as id, c.role, c.name, c.email, p.job, p.home_line_id "
        "from member_contacts(:t) c left join member_profile p on p.tenant_id = :t and p.user_id = c.user_id) m",
        [], {"t": UUID(str(tenant_id))}, cursor, limit, member)


def _require_line(s: ServiceSession, tenant_id: UUID, line_id: UUID | str) -> UUID:
    # service_role bypasses RLS, so the company is checked here.
    lid = UUID(str(line_id))
    if one_or_none(s, "select 1 as ok from line where id = :l and tenant_id = :t", l=lid, t=tenant_id) is None:
        raise StoreNotFound("Line not found")
    return lid


def _require_manager(s: ServiceSession, tenant_id: UUID | str, actor: UUID | str, what: str) -> None:
    if not can_manage(_require_member(s, tenant_id, actor)):
        raise TenantForbidden(f"Only owners and admins {what}")


def _invite(r) -> Invite:
    return Invite(id=r.id, tenant_id=r.tenant_id, email=r.email, role=r.role, expires_at=r.expires_at,
                  job=r.job, line_id=r.line_id)


_INVITE_COLS = "id, tenant_id, email, role, expires_at, job, line_id"


def create_invite(s: ServiceSession, tenant_id: UUID | str, actor: UUID | str, email: str, role: str,
                  *, job: str | None = None, line_id: UUID | str | None = None,
                  now: datetime | None = None) -> tuple[Invite, str]:
    """Owner/admin invites ``email`` with ``role``, and optionally a job and a line. Returns (invite, plaintext
    token shown once). An older pending invite for the same address stops working."""
    _require_manager(s, tenant_id, actor, "invite members")
    e, rl = validate_invite(email, role)
    t = UUID(str(tenant_id))
    if job is not None:
        job_setup(job)
    elif line_id is not None:
        raise StoreInvalidInput("Choose a job to go with the line", details={"field": "job"})
    line = _require_line(s, t, line_id) if line_id is not None else None
    at = _now(now)
    execute(s, "update tenant_invite set revoked_at = :n, expires_at = least(expires_at, :n) "
               "where tenant_id = :t and email = :e and accepted_at is null and revoked_at is null", t=t, e=e, n=at)
    token = new_token()
    r = one_or_none(
        s, "insert into tenant_invite (tenant_id, email, role, token_hash, invited_by, created_at, expires_at, job, "
           f"line_id) values (:t, :e, :r, :h, :a, :c, :x, :j, :l) returning {_INVITE_COLS}",
        t=t, e=e, r=rl, h=hash_token(token), a=UUID(str(actor)), c=at, x=invite_expiry(at), j=job, l=line)
    return _invite(r), token


def list_invites(s: ServiceSession, tenant_id: UUID | str, actor: UUID | str,
                 cursor: str | None = None, limit: int | None = None) -> Page[Invite]:
    """Invites not yet accepted, including expired ones (they can be resent). Owner/admin only: they hold emails."""
    _require_manager(s, tenant_id, actor, "see invites")
    return paged_by_id(
        s, "tenant_invite",
        f"select * from (select {_INVITE_COLS} from tenant_invite where tenant_id = :t and accepted_at is null "
        "and revoked_at is null) i", [], {"t": UUID(str(tenant_id))}, cursor, limit, _invite)


def revoke_invite(s: ServiceSession, tenant_id: UUID | str, actor: UUID | str, invite_id: UUID | str,
                  *, now: datetime | None = None) -> None:
    _require_manager(s, tenant_id, actor, "cancel invites")
    n = execute(s, "update tenant_invite set revoked_at = :n, expires_at = least(expires_at, :n) "
                   "where id = :i and tenant_id = :t and accepted_at is null and revoked_at is null",
                i=UUID(str(invite_id)), t=UUID(str(tenant_id)), n=_now(now))
    if n != 1:
        raise StoreNotFound("Invite not found")


def _apply_job(s: ServiceSession, tenant_id: UUID, user_id: UUID, by: UUID, job: str,
               line_id: UUID | None) -> UUID | None:
    """Set the person's job and put them on the line (the one given, else the one they already have)."""
    setup = job_setup(job)
    if line_id is None:
        r = one_or_none(s, "select coalesce((select home_line_id from member_profile where tenant_id = :t and "
                           "user_id = :u), (select line_id from line_owner where tenant_id = :t and user_id = :u "
                           "order by created_at, line_id limit 1)) as id", t=tenant_id, u=user_id)
        line_id = r.id
    execute(s, "insert into member_profile (tenant_id, user_id, persona, job, home_line_id, updated_by) "
               "values (:t, :u, :p, :j, :l, :by) on conflict (tenant_id, user_id) do update set "
               "persona = excluded.persona, job = excluded.job, job_before = null, "
               "home_line_id = excluded.home_line_id, "
               "updated_by = excluded.updated_by, updated_at = now()",
            t=tenant_id, u=user_id, p=setup.persona, j=job, l=line_id, by=by)
    if line_id is not None:
        execute(s, "insert into line_owner (tenant_id, line_id, user_id, role, confirmed, created_by) "
                   "values (:t, :l, :u, :r, true, :by) on conflict (tenant_id, line_id, user_id) "
                   "do update set role = excluded.role, confirmed = true",
                t=tenant_id, l=line_id, u=user_id, r=setup.line_owner_role, by=by)
        execute(s, "insert into line_member (tenant_id, line_id, user_id, role, display_name, added_by) "
                   "values (:t, :l, :u, :r, coalesce((select display_name from tenant_member where tenant_id = :t "
                   "and user_id = :u), :n), :by) on conflict (line_id, user_id) "
                   "do update set role = excluded.role, until = null, updated_at = now()",
                t=tenant_id, l=line_id, u=user_id, r=setup.line_member_role, n=setup.label, by=by)
    return line_id


def accept_invite(s: ServiceSession, token: str, user_id: UUID | str, *, name: str | None = None,
                  now: datetime | None = None) -> Membership:
    """Join the invite's tenant. Unknown, expired, revoked or used tokens are all StoreNotFound (no oracle). The
    invite's job and line apply to a person who joins with it, never to someone who already belongs."""
    u = UUID(str(user_id))
    r = one_or_none(
        s, "update tenant_invite set accepted_at = :n, accepted_by = :u "
           "where token_hash = :h and accepted_at is null and revoked_at is null and expires_at > :n "
           "returning tenant_id, role, job, line_id, invited_by",
        h=hash_token(token or ""), u=u, n=_now(now))
    if r is None:
        raise StoreNotFound("Invite not found or expired")
    joined = execute(s, "insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r) "
                        "on conflict (tenant_id, user_id) do nothing", t=r.tenant_id, u=u, r=r.role)
    if clean_name(name):
        execute(s, "update tenant_member set display_name = :n where tenant_id = :t and user_id = :u",
                t=r.tenant_id, u=u, n=clean_name(name))
    line = None
    if joined == 1 and r.job is not None:
        line = _apply_job(s, r.tenant_id, u, r.invited_by or u, r.job, r.line_id)
    m = one_or_none(s, "select m.tenant_id, t.name, m.role from tenant_member m join tenant t on t.id = m.tenant_id "
                       "where m.tenant_id = :t and m.user_id = :u", t=r.tenant_id, u=u)
    return Membership(tenant_id=m.tenant_id, tenant_name=m.name, role=m.role,
                      job=r.job if joined == 1 else None, line_id=line)


def update_member(s: ServiceSession, tenant_id: UUID | str, actor: UUID | str, user_id: UUID | str, *,
                  job: str | None = None, line_id: UUID | str | None = None, name: str | None = None) -> None:
    """Owner/admin change someone's job or line; a name may also be set by the person themselves."""
    t, a, u = UUID(str(tenant_id)), UUID(str(actor)), UUID(str(user_id))
    actor_role = _require_member(s, t, a)
    if not can_manage(actor_role) and (a != u or job is not None or line_id is not None):
        raise TenantForbidden("Only owners and admins change jobs")
    target = get_role(s, t, u)
    if target is None:
        raise StoreNotFound("Member not found")
    if target == "owner" and actor_role != "owner":
        raise TenantForbidden("Only an owner can change an owner")
    if clean_name(name):
        execute(s, "update tenant_member set display_name = :n where tenant_id = :t and user_id = :u",
                t=t, u=u, n=clean_name(name))
    if job is None and line_id is None:
        return
    if job is None:
        r = one_or_none(s, "select job from member_profile where tenant_id = :t and user_id = :u", t=t, u=u)
        if r is None or r.job is None:
            raise StoreInvalidInput("Choose a job to go with the line", details={"field": "job"})
        job = r.job
    _apply_job(s, t, u, a, job, _require_line(s, t, line_id) if line_id is not None else None)


def set_job_from_idp(s: ServiceSession, tenant_id: UUID | str, user_id: UUID | str, job: str | None) -> bool:
    """The identity provider's role gives (or takes away) a job (brief 335). The person's own view is left alone; a
    person with no profile yet opens on the job's workspace. False when they are not a member."""
    t, u = UUID(str(tenant_id)), UUID(str(user_id))
    setup = job_setup(job) if job is not None else None
    role = get_role(s, t, u)
    if role is None:
        return False
    persona = setup.persona if setup else ("manager" if can_manage(role) else "engineer")
    execute(s, "insert into member_profile (tenant_id, user_id, persona, job) values (:t, :u, :p, :j) "
               "on conflict (tenant_id, user_id) do update set job = excluded.job, job_before = null, updated_at = now()",
            t=t, u=u, p=persona, j=job)
    return True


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
    # A person invited again starts from the new invite, not from their old job and lines.
    for table in ("member_profile", "line_owner", "line_member"):
        execute(s, f"delete from {table} where tenant_id = :t and user_id = :u", t=t, u=u)


def members_among(s: TenantSession, user_ids: set[str]) -> set[str]:
    """Which of these people are members of the session's company (brief 371)."""
    from uuid import UUID

    from ._sql import rows

    return {str(r.user_id) for r in rows(
        s, "select user_id from tenant_member where tenant_id = :t and user_id = any(cast(:u as uuid[]))",
        t=s.tenant_id, u=[str(UUID(str(x))) for x in user_ids])}
