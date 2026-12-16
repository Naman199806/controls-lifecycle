"""Access by role and department (brief 230): what the database knows about the caller, the plant admins' widenings
and the "Request access" ticket. The matrix itself is ``rules.access``; this module imports no rules (they are
siblings), so the API joins the two. Table (0230): access_grant. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional
from uuid import UUID

from . import audit, contribution, org, permissions, personas, tickets
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession

ALL_LEVELS = "*"
MAX_GRANTS = 500


@dataclass(frozen=True)
class Grant:
    page_key: str
    department: str
    level: Optional[str]                        # None = every level
    access: str


@dataclass(frozen=True)
class Facts:
    """Everything about one caller that decides access."""
    user_id: str
    department: Optional[str]
    level: Optional[str]
    persona: Optional[str]
    org_configured: bool
    admin: bool
    has_reports: bool
    contribution_off: bool
    visible_people: Optional[tuple[str, ...]]   # None = everyone (admins and the operations role)


def facts(s: TenantSession, chart: Any = None) -> Facts:
    chart = chart or org.load(s)
    me = str(s.user_id)
    seat, dept = chart.position_of(me), chart.department_of(me)
    try:
        persona = personas.get_profile(s).persona
    except StoreNotFound:
        persona = None
    visible = None if chart.sees_all(me) else tuple(dict.fromkeys([me, *chart.subtree(me)]))
    return Facts(me, dept.key if dept else None, seat.level if seat else None, persona, bool(chart.positions),
                 permissions.context(s).tenant_admin, bool(chart.subtree(me, direct_only=True)),
                 contribution.get_mode(s) == "off", visible)


def department_key(s: TenantSession, id_or_key: str, chart: Any = None) -> Optional[str]:
    """The key of a department named by key or by id (plant departments have their own ids)."""
    if id_or_key in org.DEPARTMENT_KEYS:
        return id_or_key
    found = (chart.departments if chart else org.departments(s))
    return next((d.key for d in found if d.id == id_or_key), None)


def grants(s: TenantSession) -> list[Grant]:
    return [Grant(r.page_key, r.department_key, None if r.level == ALL_LEVELS else r.level, r.access) for r in rows(
        s, "select page_key, department_key, level, access from access_grant where tenant_id = :t "
           "order by page_key, department_key, level limit :n", t=s.tenant_id, n=MAX_GRANTS)]


def _record(s: TenantSession, action: str, g: Grant, before: Optional[str], after: Optional[str]) -> None:
    audit.record(s, action, source="app", target_table="access_grant", target_id=g.page_key,
                 detail={"page": g.page_key, "department": g.department, "level": g.level or ALL_LEVELS,
                         "before": before, "after": after})


def _current(s: TenantSession, g: Grant) -> Optional[str]:
    r = one_or_none(s, "select access from access_grant where tenant_id = :t and page_key = :k and department_key = :d "
                       "and level = :l", t=s.tenant_id, k=g.page_key, d=g.department, l=g.level or ALL_LEVELS)
    return r.access if r else None


def add_grant(s: TenantSession, g: Grant) -> None:
    """Owners and admins only. The caller has checked with ``rules.access.check_grant`` that this only widens."""
    permissions.require_admin(s, "widen a page")
    before = _current(s, g)
    if before is None and len(grants(s)) >= MAX_GRANTS:
        raise StoreInvalidInput(f"At most {MAX_GRANTS} changes")
    execute(s, "insert into access_grant (tenant_id, page_key, department_key, level, access, created_by) values "
               "(:t, :k, :d, :l, :a, :u) on conflict (tenant_id, page_key, department_key, level) "
               "do update set access = :a, created_by = :u, created_at = now()",
            t=s.tenant_id, k=g.page_key, d=g.department, l=g.level or ALL_LEVELS, a=g.access, u=s.user_id)
    _record(s, "access.widened", g, before, g.access)


def remove_grant(s: TenantSession, page_key: str, department: str, level: Optional[str]) -> None:
    """Back to the fixed matrix for this cell."""
    permissions.require_admin(s, "change page access")
    g = Grant(page_key, department, level, "")
    before = _current(s, g)
    if before is None:
        raise StoreNotFound("That change is not there")
    execute(s, "delete from access_grant where tenant_id = :t and page_key = :k and department_key = :d and level = :l",
            t=s.tenant_id, k=page_key, d=department, l=level or ALL_LEVELS)
    _record(s, "access.widening_removed", g, before, None)


def admins(s: TenantSession) -> list[tuple[str, str]]:
    """(user id, name) of the tenant's owners and admins, owners first."""
    got = rows(s, "select m.user_id, coalesce((select p.name from org_person p where p.tenant_id = m.tenant_id and "
                  "p.id = m.user_id), (select t.user_name from team_member t where t.tenant_id = m.tenant_id and "
                  "t.user_id = m.user_id limit 1)) as name from tenant_member m where m.tenant_id = :t and m.role in "
                  "('owner', 'admin') order by (m.role <> 'owner'), name nulls last, m.user_id limit 20", t=s.tenant_id)
    return [(str(r.user_id), (r.name or "your plant admin").strip() or "your plant admin") for r in got]


def request_access(s: TenantSession, *, label: str, your_name: str) -> dict[str, Any]:
    """A ticket owned by an admin. Asking twice returns the open ticket instead of making another."""
    boss = admins(s)
    if not boss:
        raise StoreInvalidInput("This company has no admin to ask")
    title = f"Access request: {label}"[:tickets.MAX_TITLE]
    old = one_or_none(s, "select id, number from ticket where tenant_id = :t and created_by = :u and title = :ti and "
                         "status not in ('done', 'verified') order by number desc limit 1",
                      t=s.tenant_id, u=s.user_id, ti=title)
    if old:
        return {"ticket_id": str(old.id), "number": old.number, "admin_name": boss[0][1], "already": True}
    plant = one_or_none(s, "select id from plant where tenant_id = :t order by name, id limit 1", t=s.tenant_id)
    if plant is None:
        raise StoreInvalidInput("Add a plant before asking for access: a request is a ticket on a plant")
    me = (UUID(str(s.user_id)), your_name.strip()[:120] or "Member")
    made = tickets.create(s, plant.id, title=title, by=me, owner=(UUID(boss[0][0]), boss[0][1]),
                          description=f"{me[1]} asks to open {label}. An admin can change their position in "
                                      "Settings > Org, or widen the page for their role.")
    return {"ticket_id": str(made["id"]), "number": made["number"], "admin_name": boss[0][1], "already": False}


__all__ = ["ALL_LEVELS", "Facts", "Grant", "MAX_GRANTS", "add_grant", "admins", "department_key", "facts", "grants",
           "remove_grant", "request_access"]
