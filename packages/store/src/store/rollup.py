"""Reads the plant and company roll-up needs (brief 219), and the operations grant. Everything under tenant RLS."""
from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreNotFound
from .permissions import require_admin
from .session import TenantSession

MAX_LINES = 200                                        # one request; more is reported as truncated
MAX_PEOPLE = 500


def plants(s: TenantSession) -> list[tuple[str, str]]:
    return [(str(r.id), r.name) for r in rows(
        s, "select id, name from plant where tenant_id = :t order by name, id limit :n", t=s.tenant_id, n=MAX_LINES)]


def team_plants(s: TenantSession) -> set[str]:
    return {str(r.plant_id) for r in rows(
        s, "select distinct t.plant_id from team_member m join team t on t.id = m.team_id where m.user_id = :u", u=s.user_id)}


def is_operations(s: TenantSession) -> bool:
    return one_or_none(s, "select 1 from operations_member where tenant_id = :t and user_id = :u",
                       t=s.tenant_id, u=s.user_id) is not None


def ticket_counts(s: TenantSession, line_id: UUID, today: date) -> tuple[int, int]:
    """(open, overdue) tickets of a line. Restricted tickets are not counted, as in the weekly review (212)."""
    r = one_or_none(s, "select count(*) as open, count(*) filter (where due_on < :d) as overdue from ticket "
                       "where line_id = :l and not restricted and status not in ('done', 'verified')", l=line_id, d=today)
    return (int(r.open), int(r.overdue)) if r else (0, 0)


def machine_models(s: TenantSession, line_id: UUID) -> dict[str, str]:
    return {str(r.id): r.model for r in rows(
        s, "select m.id, mr.model from machine m join machine_record mr on mr.machine_id = m.id "
           "where m.line_id = :l and mr.model is not null", l=line_id)}


# ---- the operations grant ---------------------------------------------------------------------------------------------

def operations_people(s: TenantSession) -> list[dict[str, Any]]:
    """Every member of the company and whether they hold the operations role. Admins only."""
    require_admin(s, "see who has the operations role")
    return [{"user_id": str(r.user_id), "name": r.name, "tenant_role": r.role, "operations": bool(r.operations)}
            for r in rows(
                s, "select m.user_id, m.role, (select tm.user_name from team_member tm where tm.user_id = m.user_id "
                   "and tm.tenant_id = m.tenant_id limit 1) as name, exists (select 1 from operations_member o "
                   "where o.tenant_id = m.tenant_id and o.user_id = m.user_id) as operations "
                   "from tenant_member m where m.tenant_id = :t order by m.role, m.user_id limit :n",
                t=s.tenant_id, n=MAX_PEOPLE)]


def set_operations(s: TenantSession, user_id: UUID, on: bool) -> None:
    require_admin(s, "give the operations role")
    if one_or_none(s, "select 1 from tenant_member where tenant_id = :t and user_id = :u",
                   t=s.tenant_id, u=user_id) is None:
        raise StoreNotFound(f"user {user_id} is not a member")
    if on:
        execute(s, "insert into operations_member (tenant_id, user_id, granted_by) values (:t, :u, :by) "
                   "on conflict do nothing", t=s.tenant_id, u=user_id, by=s.user_id)
    else:
        execute(s, "delete from operations_member where tenant_id = :t and user_id = :u", t=s.tenant_id, u=user_id)


__all__ = ["MAX_LINES", "is_operations", "machine_models", "operations_people", "plants", "set_operations",
           "team_plants", "ticket_counts"]
