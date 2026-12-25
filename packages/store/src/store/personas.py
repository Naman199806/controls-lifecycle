"""Personas and line ownership (brief 104).

A persona shapes the app for one member of one tenant: where they land, which sidebar they see and how dense
the pages are. ``engineer`` (owns a line, lands on it), ``manager`` (plant scorecard and line stories) and
``maintenance`` (my work). Personas are UI shaping, NOT a security boundary: what a caller may do comes from API
scopes, the tenant role and the JOB an owner or admin gave (brief 335), never from the persona. Nothing here
changes a job: that is store.tenants.

No profile row means "the default for my tenant role" (owner/admin -> manager, member/viewer -> engineer).
A member changes their own profile; tenant owners/admins change anyone's profile and who owns which line.
That rule is checked here (clean 403) and again by RLS in 0037.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .tenants import MANAGER_ROLES, TenantForbidden, job_setup

PERSONAS = ("engineer", "manager", "maintenance", "quality", "controls")
LINE_ROLES = ("owner", "member")
MAX_MEMBERS = 500
MAX_MY_LINES = 200
_UNSET: Any = object()


@dataclass(frozen=True)
class LineAssignment:
    line_id: UUID
    user_id: UUID
    role: str
    created_at: datetime
    confirmed: bool = True


@dataclass(frozen=True)
class Profile:
    user_id: UUID
    tenant_role: str
    persona: str
    persona_source: str                     # "chosen" (a row exists) or "default" (from the tenant role)
    chosen_home_line_id: Optional[UUID]     # what the member picked, if anything
    home_line_id: Optional[UUID]            # chosen, else the first line they own, else the first they work on
    lines: list[LineAssignment]
    updated_at: Optional[datetime]
    job: Optional[str] = None               # brief 330: operator, technician, ... (set by an invite or an admin)
    job_before: Optional[str] = None        # migration 0335: the job they had before it wrote their role down

    @property
    def operator_home(self) -> bool:
        """Home opens on the line, stop and handover: an operator who is still looking at the operator's workspace."""
        return "operator" in (self.job, self.job_before) and self.persona == "maintenance"


# ---- pure rules ----------------------------------------------------------------------------

def default_persona(tenant_role: Optional[str]) -> str:
    """Owners and admins run the plant: manager. Everyone else starts as a line engineer."""
    return "manager" if tenant_role in MANAGER_ROLES else "engineer"


def check_persona(persona: str) -> None:
    if persona not in PERSONAS:
        raise StoreInvalidInput(f"persona must be one of {list(PERSONAS)}",
                                details={"field": "persona", "allowed": list(PERSONAS)})


def check_line_role(role: str) -> None:
    if role not in LINE_ROLES:
        raise StoreInvalidInput(f"role must be one of {list(LINE_ROLES)}",
                                details={"field": "role", "allowed": list(LINE_ROLES)})


def resolve_home_line(chosen: Optional[UUID], lines: Sequence[LineAssignment]) -> Optional[UUID]:
    """The chosen home line, else the oldest line owned, else the oldest line worked on."""
    if chosen is not None:
        return chosen
    ordered = sorted(lines, key=lambda x: (x.role != "owner", x.created_at, str(x.line_id)))
    return ordered[0].line_id if ordered else None


# ---- helpers -------------------------------------------------------------------------------

def _role_of(s: TenantSession, user_id: UUID) -> Optional[str]:
    r = one_or_none(s, "select role from tenant_member where tenant_id = :t and user_id = :u",
                    t=s.tenant_id, u=user_id)
    return r.role if r else None


def _require_member(s: TenantSession, user_id: UUID) -> str:
    role = _role_of(s, user_id)
    if role is None:
        raise StoreNotFound(f"user {user_id} is not a member of this tenant",
                            details={"table": "tenant_member", "id": str(user_id)})
    return role


def _require_admin(s: TenantSession, action: str) -> None:
    if _role_of(s, s.user_id) not in MANAGER_ROLES:
        raise TenantForbidden(f"only an owner or admin can {action}", details={"action": action})


def _map_assignment(r: Any) -> LineAssignment:
    return LineAssignment(line_id=r.line_id, user_id=r.user_id, role=r.role, created_at=r.created_at,
                          confirmed=r.confirmed)


_A_COLS = "line_id, user_id, role, created_at, confirmed"


def _profile(user_id: UUID, role: str, row: Any, assignments: list[LineAssignment]) -> Profile:
    chosen = row.home_line_id if row else None
    return Profile(user_id=user_id, tenant_role=role,
                   persona=row.persona if row else default_persona(role),
                   persona_source="chosen" if row else "default",
                   chosen_home_line_id=chosen, home_line_id=resolve_home_line(chosen, assignments),
                   lines=assignments, updated_at=row.updated_at if row else None,
                   job=row.job if row else None, job_before=row.job_before if row else None)


# ---- profiles ------------------------------------------------------------------------------

def get_profile(s: TenantSession, user_id: Optional[UUID] = None) -> Profile:
    """A member's profile (default: the caller). StoreNotFound when they are not a member of this tenant."""
    uid = user_id or s.user_id
    role = _require_member(s, uid)
    row = one_or_none(s, "select persona, home_line_id, job, job_before, updated_at from member_profile "
                         "where tenant_id = :t and user_id = :u", t=s.tenant_id, u=uid)
    return _profile(uid, role, row, lines_for(s, uid))


def set_profile(s: TenantSession, user_id: UUID, *, persona: Optional[str] = _UNSET,
                home_line_id: Optional[UUID] = _UNSET) -> Profile:
    """Change persona and/or home line (None clears the home line). Your own, or anyone's as owner/admin."""
    if user_id != s.user_id:
        _require_admin(s, "change another member's persona")
    role = _require_member(s, user_id)
    if persona is not _UNSET:
        check_persona(persona)                         # type: ignore[arg-type]
    if home_line_id not in (_UNSET, None):
        require_visible(s, "line", home_line_id)       # type: ignore[arg-type]
    cur = one_or_none(s, "select persona, home_line_id from member_profile where tenant_id = :t and user_id = :u",
                      t=s.tenant_id, u=user_id)
    new_persona = persona if persona is not _UNSET else (cur.persona if cur else default_persona(role))
    new_home = home_line_id if home_line_id is not _UNSET else (cur.home_line_id if cur else None)
    execute(s, "insert into member_profile (tenant_id, user_id, persona, home_line_id, updated_by) "
               "values (:t, :u, :p, :h, :by) on conflict (tenant_id, user_id) do update set "
               "persona = excluded.persona, home_line_id = excluded.home_line_id, "
               "updated_by = excluded.updated_by, updated_at = now()",
            t=s.tenant_id, u=user_id, p=new_persona, h=new_home, by=s.user_id)
    return get_profile(s, user_id)


def reset_profile(s: TenantSession, user_id: UUID) -> Profile:
    """Back to the default view (the job's, else the tenant role's), no chosen home line. The job stays."""
    if user_id != s.user_id:
        _require_admin(s, "reset another member's persona")
    _require_member(s, user_id)
    cur = one_or_none(s, "select job from member_profile where tenant_id = :t and user_id = :u",
                      t=s.tenant_id, u=user_id)
    if cur is None or cur.job is None:
        execute(s, "delete from member_profile where tenant_id = :t and user_id = :u", t=s.tenant_id, u=user_id)
    else:
        execute(s, "update member_profile set persona = :p, home_line_id = null, updated_by = :by, updated_at = now() "
                   "where tenant_id = :t and user_id = :u",
                t=s.tenant_id, u=user_id, p=job_setup(cur.job).persona, by=s.user_id)
    return get_profile(s, user_id)


def list_profiles(s: TenantSession) -> list[Profile]:
    """Every member of the tenant with their effective persona and lines (bounded: MAX_MEMBERS)."""
    members = rows(s, "select user_id, role from tenant_member where tenant_id = :t order by user_id limit :n",
                   t=s.tenant_id, n=MAX_MEMBERS)
    prof = {r.user_id: r for r in rows(s, "select user_id, persona, home_line_id, job, job_before, updated_at from member_profile "
                                          "where tenant_id = :t", t=s.tenant_id)}
    by_user: dict[UUID, list[LineAssignment]] = {}
    for r in rows(s, f"select {_A_COLS} from line_owner where tenant_id = :t order by created_at, line_id",
                  t=s.tenant_id):
        by_user.setdefault(r.user_id, []).append(_map_assignment(r))
    return [_profile(m.user_id, m.role, prof.get(m.user_id), by_user.get(m.user_id, [])) for m in members]


# ---- line ownership ------------------------------------------------------------------------

def lines_for(s: TenantSession, user_id: Optional[UUID] = None) -> list[LineAssignment]:
    """Lines a member owns or works on, oldest assignment first."""
    return [_map_assignment(r) for r in rows(
        s, f"select {_A_COLS} from line_owner where tenant_id = :t and user_id = :u order by created_at, line_id",
        t=s.tenant_id, u=user_id or s.user_id)]


def list_line_people(s: TenantSession, line_id: UUID) -> list[LineAssignment]:
    """Who owns and who works on a line (404 for a line the caller cannot see)."""
    require_visible(s, "line", line_id)
    return [_map_assignment(r) for r in rows(
        s, f"select {_A_COLS} from line_owner where line_id = :l order by role desc, created_at", l=line_id)]


def assign_line(s: TenantSession, line_id: UUID, user_id: UUID, role: str = "owner") -> LineAssignment:
    """Owner/admin: make a member the owner of a line, or a member working on it (upsert)."""
    check_line_role(role)
    _require_admin(s, "assign lines")
    require_visible(s, "line", line_id)
    _require_member(s, user_id)
    r = one_or_none(s, f"insert into line_owner (tenant_id, line_id, user_id, role, confirmed, created_by) "
                       f"values (:t, :l, :u, :r, true, :by) on conflict (tenant_id, line_id, user_id) "
                       f"do update set role = excluded.role, confirmed = true returning {_A_COLS}",
                    t=s.tenant_id, l=line_id, u=user_id, r=role, by=s.user_id)
    return _map_assignment(r)


def set_my_lines(s: TenantSession, line_ids: Sequence[UUID], role: str = "owner") -> list[LineAssignment]:
    """The caller picks the lines they own (or work on): their assignments become exactly ``line_ids``. New rows
    are unconfirmed until an owner/admin confirms them; rows already there keep their role and confirmation."""
    check_line_role(role)
    wanted = list(dict.fromkeys(line_ids))
    if len(wanted) > MAX_MY_LINES:
        raise StoreInvalidInput(f"at most {MAX_MY_LINES} lines", details={"field": "line_ids"})
    for lid in wanted:
        require_visible(s, "line", lid)
    have = {a.line_id: a for a in lines_for(s)}
    for lid in have:
        if lid not in wanted:
            execute(s, "delete from line_owner where tenant_id = :t and line_id = :l and user_id = :u",
                    t=s.tenant_id, l=lid, u=s.user_id)
    for lid in wanted:
        if lid not in have:
            # clock_timestamp(), not now(): rows inserted in one transaction keep the order they were picked in,
            # so the first line picked stays first (and becomes the home line).
            execute(s, "insert into line_owner (tenant_id, line_id, user_id, role, confirmed, created_by, created_at) "
                       "values (:t, :l, :u, :r, false, :u, clock_timestamp())", t=s.tenant_id, l=lid, u=s.user_id, r=role)
    return lines_for(s)


def unassign_line(s: TenantSession, line_id: UUID, user_id: UUID) -> None:
    """Owner/admin: take a member off a line."""
    _require_admin(s, "assign lines")
    n = execute(s, "delete from line_owner where tenant_id = :t and line_id = :l and user_id = :u",
                t=s.tenant_id, l=line_id, u=user_id)
    if n != 1:
        raise StoreNotFound("that member is not on this line", details={"table": "line_owner"})


__all__ = ["LINE_ROLES", "LineAssignment", "PERSONAS", "Profile", "assign_line", "check_line_role", "check_persona",
           "default_persona", "get_profile", "list_line_people", "list_profiles", "lines_for", "reset_profile",
           "resolve_home_line", "set_my_lines", "set_profile", "unassign_line"]
