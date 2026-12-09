"""Line members (brief 128): who may read a line's main, with a role and, for contractors, an end date.

* ``line_member``: one row per (line, person) with a role (owner | engineer | maintenance | operator | viewer |
  contractor). A contractor has an end date; from the day after it the row grants nothing (the database decides,
  via ``line_can_read``, so it needs no job to run).
* ``tenant_line_access``: "everyone in the plant can read every line", default on so nothing breaks. Off: only
  company owners/admins and people with a live line_member row read a line's main.
* An expired row denies even while the setting is on (the plant scoped that person to the line on purpose).
* Only company owners/admins and the line's own owners add, change or remove members; only owners/admins change
  the setting. RLS checks it again (``line_can_manage`` / ``my_admin_tenant_ids``).
* ``main_for_machine``: the released line main items for one machine (its own, then line-wide), what the floor card
  shows and what the floor app keeps offline.

Read-only toward plant systems; nothing here decides whether a part is compatible or safe to install.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Optional
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .line_hub import AnswerSource, MainItem, _MAIN_SELECT, _map_main, answer_sources
from .session import TenantSession
from .tenant_admin import TenantForbidden
from .walkdowns import uuid7

ROLES = ("owner", "engineer", "maintenance", "operator", "viewer", "contractor")
MAX_MEMBERS = 500
MAX_MACHINE_ITEMS = 200
MAX_EXPIRING_DAYS = 365


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


@dataclass(frozen=True)
class LineMember:
    id: UUID
    line_id: UUID
    user_id: UUID
    role: str
    display_name: str
    until: Optional[date]
    added_by: Optional[UUID]
    created_at: datetime
    expired: bool = False

    @property
    def active(self) -> bool:
        return not self.expired


@dataclass(frozen=True)
class LineAccess:
    everyone_reads_every_line: bool
    updated_at: Optional[datetime] = None


_COLS = ("id, line_id, user_id, role, display_name, until, added_by, created_at, "
         "(until is not null and until < current_date) as expired")


def _map(r: Any) -> LineMember:
    return LineMember(id=r.id, line_id=r.line_id, user_id=r.user_id, role=r.role, display_name=r.display_name,
                      until=r.until, added_by=r.added_by, created_at=r.created_at, expired=bool(r.expired))


def _name(v: Optional[str]) -> str:
    t = " ".join((v or "").split())
    if not t:
        raise _bad("display_name", "display name is required")
    if len(t) > 120:
        raise _bad("display_name", "display name must be at most 120 characters")
    return t


def _check_role(role: str, until: Optional[date]) -> None:
    if role not in ROLES:
        raise _bad("role", "unknown role", allowed=list(ROLES))
    if role == "contractor" and until is None:
        raise _bad("until", "a contractor needs an end date")


def today(s: TenantSession) -> date:
    """The database's date: the same clock ``line_can_read`` uses for end dates (UTC on managed Postgres)."""
    return one_or_none(s, "select current_date as d").d


def _check_until(s: TenantSession, until: Optional[date]) -> None:
    if until is not None and until < today(s):
        raise _bad("until", "the end date can not be in the past")


def _require_manager(s: TenantSession, line_id: UUID) -> None:
    require_visible(s, "line", line_id)
    r = one_or_none(s, "select line_can_manage(:t, :l) as ok", t=s.tenant_id, l=line_id)
    if r is None or not r.ok:
        raise TenantForbidden("Only owners, admins and the line's owners manage who is on a line")


# ---- members -----------------------------------------------------------------------------------

def list_for_line(s: TenantSession, line_id: UUID) -> list[LineMember]:
    """Everyone on the line, expired contractors included (an owner should see who lapsed), by name."""
    require_visible(s, "line", line_id)
    return [_map(r) for r in rows(s, f"select {_COLS} from line_member where line_id = :l "
                                     "order by display_name, id limit :n", l=line_id, n=MAX_MEMBERS)]


def add(s: TenantSession, line_id: UUID, user_id: UUID, role: str, display_name: str, *,
        until: Optional[date] = None) -> LineMember:
    _check_role(role, until)
    _check_until(s, until)
    name = _name(display_name)
    _require_manager(s, line_id)
    if one_or_none(s, "select 1 from tenant_member where tenant_id = :t and user_id = :u",
                   t=s.tenant_id, u=user_id) is None:
        raise _bad("user_id", "that person is not a member of this company")
    try:
        r = one_or_none(s, f"""insert into line_member (id, tenant_id, line_id, user_id, role, display_name, until,
                                                        added_by)
                               values (:id, :t, :l, :u, :role, :n, :until, :me) returning {_COLS}""",
                        id=uuid7(), t=s.tenant_id, l=line_id, u=user_id, role=role, n=name, until=until, me=s.user_id)
    except IntegrityError as e:
        raise _bad("user_id", "that person is already on this line") from e
    return _map(r)


def get(s: TenantSession, member_id: UUID) -> LineMember:
    r = one_or_none(s, f"select {_COLS} from line_member where id = :i", i=member_id)
    if r is None:
        raise StoreNotFound(f"line member {member_id} not found",
                            details={"table": "line_member", "id": str(member_id)})
    return _map(r)


_UNSET: Any = object()


def update(s: TenantSession, member_id: UUID, *, role: Optional[str] = None, until: Any = _UNSET,
           display_name: Optional[str] = None) -> LineMember:
    cur = get(s, member_id)
    _require_manager(s, cur.line_id)
    new_role = role if role is not None else cur.role
    new_until = cur.until if until is _UNSET else until
    _check_role(new_role, new_until)
    if until is not _UNSET:
        _check_until(s, new_until)
    name = _name(display_name) if display_name is not None else cur.display_name
    r = one_or_none(s, f"update line_member set role = :role, until = :until, display_name = :n, updated_at = now() "
                       f"where id = :i returning {_COLS}", role=new_role, until=new_until, n=name, i=member_id)
    if r is None:
        raise StoreNotFound(f"line member {member_id} not found",
                            details={"table": "line_member", "id": str(member_id)})
    return _map(r)


def remove(s: TenantSession, member_id: UUID) -> None:
    cur = get(s, member_id)
    _require_manager(s, cur.line_id)
    if execute(s, "delete from line_member where id = :i", i=member_id) == 0:
        raise StoreNotFound(f"line member {member_id} not found",
                            details={"table": "line_member", "id": str(member_id)})


def expiring(s: TenantSession, line_id: UUID, *, within_days: int = 14) -> list[LineMember]:
    """Contractors whose access ends within ``within_days`` (today included), soonest first."""
    require_visible(s, "line", line_id)
    n = max(0, min(int(within_days), MAX_EXPIRING_DAYS))
    return [_map(r) for r in rows(s, f"select {_COLS} from line_member where line_id = :l and until is not null "
                                     "and until >= current_date and until <= :last order by until, display_name, id",
                                  l=line_id, last=today(s) + timedelta(days=n))]


# ---- the tenant setting and the read check ------------------------------------------------------

def get_access(s: TenantSession) -> LineAccess:
    r = one_or_none(s, "select everyone_reads_every_line, updated_at from tenant_line_access where tenant_id = :t",
                    t=s.tenant_id)
    return LineAccess(True) if r is None else LineAccess(bool(r.everyone_reads_every_line), r.updated_at)


def set_access(s: TenantSession, everyone_reads_every_line: bool) -> LineAccess:
    ok = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    if ok is None or not ok.ok:
        raise TenantForbidden("Only owners and admins change who can read every line")
    r = one_or_none(s, """insert into tenant_line_access (tenant_id, everyone_reads_every_line, updated_by)
                          values (:t, :v, :me)
                          on conflict (tenant_id) do update set everyone_reads_every_line = excluded.everyone_reads_every_line,
                                updated_by = excluded.updated_by, updated_at = now()
                          returning everyone_reads_every_line, updated_at""",
                    t=s.tenant_id, v=bool(everyone_reads_every_line), me=s.user_id)
    return LineAccess(bool(r.everyone_reads_every_line), r.updated_at)


def can_read_line(s: TenantSession, line_id: UUID) -> bool:
    """Whether the caller reads this line's main (same rule RLS applies to library_item)."""
    require_visible(s, "line", line_id)
    r = one_or_none(s, "select line_can_read(:t, :l) as ok", t=s.tenant_id, l=line_id)
    return bool(r and r.ok)


def can_manage_line(s: TenantSession, line_id: UUID) -> bool:
    """Whether the caller may add, change or remove this line's members (owners, admins, the line's owners)."""
    require_visible(s, "line", line_id)
    r = one_or_none(s, "select line_can_manage(:t, :l) as ok", t=s.tenant_id, l=line_id)
    return bool(r and r.ok)


def my_role(s: TenantSession, line_id: UUID) -> Optional[LineMember]:
    require_visible(s, "line", line_id)
    r = one_or_none(s, f"select {_COLS} from line_member where line_id = :l and user_id = :u", l=line_id, u=s.user_id)
    return None if r is None else _map(r)


# ---- line main for a machine ------------------------------------------------------------------

def main_for_machine(s: TenantSession, machine_id: UUID) -> list[MainItem]:
    """Released line main items for one machine: its own first, then the line-wide ones. Honours line access."""
    m = one_or_none(s, "select line_id from machine where id = :m", m=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    got = [_map_main(r) for r in rows(
        s, f"{_MAIN_SELECT} where x.line_id = :l and (x.machine_id = :m or x.machine_id is null) "
           "order by (x.machine_id is null), x.title, x.id limit :n", l=m.line_id, m=machine_id,
        n=MAX_MACHINE_ITEMS)]
    return got


def card_sources(s: TenantSession, machine_id: UUID, *, limit: int = 20) -> list[AnswerSource]:
    """What the floor card and the Teams/Slack answer read for one machine, in answer-source order: this machine's
    line main items, then the line-wide ones, then only the caller's own drafts (label ``draft``). The drafts come
    from ``line_hub.answer_sources``; someone else's draft, shared or not, never appears."""
    items = main_for_machine(s, machine_id)                 # raises StoreNotFound for a missing machine
    line_id = one_or_none(s, "select line_id from machine where id = :m", m=machine_id).line_id
    main = [AnswerSource(label="line main", title=i.title, text=i.body, kind=i.kind, library_item_id=i.id,
                         revision_label=i.label) for i in items][:limit]
    drafts = [a for a in answer_sources(s, line_id, limit=limit) if a.label == "draft"]
    return main + drafts[: max(0, limit - len(main))]


__all__ = ["LineAccess", "LineMember", "MAX_MEMBERS", "ROLES", "add", "can_manage_line", "can_read_line", "card_sources", "expiring", "get",
           "get_access", "list_for_line", "main_for_machine", "my_role", "remove", "set_access", "today", "update"]
