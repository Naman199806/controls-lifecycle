"""Pilot focus (brief 141): whether the tenant sees the short five-item sidebar, and which line it is about.

* ``get_setting``: the effective setting. An admin's explicit choice (a ``tenant_focus`` row) wins; without one the
  default is ON while the tenant has a pilot (a proposed or active pilot plan, brief 115/116, or an active pilot
  tracker, brief 107) and OFF otherwise. The pilot line is returned either way, so the focus sidebar and Home know
  which line they are about.
* ``set_enabled`` / ``clear``: an owner or admin turns focus on or off, or returns to the default. RLS (0064) lets
  every member read and only owners/admins write.

Focus changes what the menu shows, never what a person may open. Nothing here touches a PLC, MES or CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Optional
from uuid import UUID

from ._sql import execute, one_or_none
from .session import TenantSession

Source = Literal["admin", "pilot", "default"]
PILOT_PLAN_STATUSES = ("proposed", "active")


@dataclass(frozen=True)
class FocusSetting:
    enabled: bool
    source: Source                    # admin: an owner/admin chose; pilot: on because of a pilot; default: off
    pilot_line_id: Optional[UUID]
    pilot_line_name: Optional[str]
    updated_by: Optional[UUID]
    updated_at: Optional[datetime]


def pilot_line(s: TenantSession) -> tuple[Optional[UUID], Optional[str]]:
    """The line of the tenant's running pilot: the newest proposed/active pilot plan, else the newest active pilot."""
    r = one_or_none(
        s,
        "select l.id, l.name from plan p join line l on l.id = p.line_id "
        "where p.kind = 'pilot' and p.status in ('proposed', 'active') order by p.id desc limit 1")
    if r is None:
        r = one_or_none(s, "select l.id, l.name from pilot p join line l on l.id = p.line_id "
                           "where p.status = 'active' order by p.id desc limit 1")
    return (r.id, r.name) if r else (None, None)


def pilot_start(s: TenantSession, line_id: UUID) -> Optional[date]:
    """The day the line's pilot started: the pilot tracker's start, else its newest non-cancelled pilot plan's."""
    r = one_or_none(s, "select start_date from pilot where line_id = :l", l=line_id)
    if r is None:
        r = one_or_none(s, "select start_date from plan where line_id = :l and kind = 'pilot' "
                           "and status <> 'cancelled' order by id desc limit 1", l=line_id)
    return r.start_date if r else None


def get_setting(s: TenantSession) -> FocusSetting:
    line_id, line_name = pilot_line(s)
    r = one_or_none(s, "select enabled, updated_by, updated_at from tenant_focus where tenant_id = :t", t=s.tenant_id)
    if r is not None:
        return FocusSetting(enabled=bool(r.enabled), source="admin", pilot_line_id=line_id, pilot_line_name=line_name,
                            updated_by=r.updated_by, updated_at=r.updated_at)
    in_pilot = line_id is not None
    return FocusSetting(enabled=in_pilot, source="pilot" if in_pilot else "default", pilot_line_id=line_id,
                        pilot_line_name=line_name, updated_by=None, updated_at=None)


def set_enabled(s: TenantSession, enabled: bool) -> FocusSetting:
    """Owner/admin only (RLS raises for anyone else). Idempotent."""
    execute(s, "insert into tenant_focus (tenant_id, enabled, updated_by, updated_at) values (:t, :e, :u, now()) "
               "on conflict (tenant_id) do update set enabled = excluded.enabled, updated_by = excluded.updated_by, "
               "updated_at = excluded.updated_at",
            t=s.tenant_id, e=bool(enabled), u=s.user_id)
    return get_setting(s)


def clear(s: TenantSession) -> FocusSetting:
    """Back to the default (on while in a pilot). For a non-admin RLS deletes nothing."""
    execute(s, "delete from tenant_focus where tenant_id = :t", t=s.tenant_id)
    return get_setting(s)
