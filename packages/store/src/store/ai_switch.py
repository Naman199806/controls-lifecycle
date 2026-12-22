"""The company "AI off" switch (brief 321), over ``tenant_ai_setting`` (db/migrations/0321_ai_switch.sql).

A new company starts with AI off (db/migrations/0323_ai_off_for_new_companies.sql).

Members read it; only owners and admins change it (checked here and again by RLS). Every change is audited in the
same transaction, so a switch cannot flip without a row in the trail.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from . import audit
from ._sql import execute, one_or_none
from .session import ServiceSession, TenantSession
from .tenants import TenantForbidden


@dataclass(frozen=True)
class AiSetting:
    ai_off: bool = False
    updated_by: UUID | None = None
    updated_at: datetime | None = None


def get(s: TenantSession) -> AiSetting:
    r = one_or_none(s, "select ai_off, updated_by, updated_at from tenant_ai_setting where tenant_id = :t",
                    t=s.tenant_id)
    return AiSetting(r.ai_off, r.updated_by, r.updated_at) if r is not None else AiSetting()


def put(s: TenantSession, ai_off: bool, *, request_id: str | None = None) -> AiSetting:
    """Turn AI off or back on for the session's company. Owner/admin only."""
    r = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    if r is None or not r.ok:
        raise TenantForbidden("Only owners and admins can turn AI on or off")
    before = get(s)
    if before.ai_off == ai_off:
        return before
    execute(s, "insert into tenant_ai_setting (tenant_id, ai_off, updated_by) values (:t, :o, :u) "
               "on conflict (tenant_id) do update set ai_off = excluded.ai_off, updated_by = excluded.updated_by, "
               "updated_at = now()", t=s.tenant_id, o=ai_off, u=s.user_id)
    audit.record(s, "ai_switch.turned_off" if ai_off else "ai_switch.turned_on", target_table="tenant_ai_setting",
                 target_id=str(s.tenant_id), request_id=request_id, detail={"ai_off": ai_off})
    return get(s)


def start_on(s: ServiceSession, tenant_id: UUID | str) -> None:
    """For the sample sandbox and the demo company, which start with AI on (new companies start off, 0323).
    A choice a person has made (``updated_by`` set) is left alone."""
    execute(s, "insert into tenant_ai_setting (tenant_id, ai_off) values (:t, false) on conflict (tenant_id) "
               "do update set ai_off = false, updated_at = now() where tenant_ai_setting.updated_by is null",
            t=UUID(str(tenant_id)))


def is_off(s: ServiceSession | TenantSession, tenant_id: UUID | str) -> bool:
    """For the model-client guard: works with the service role, which knows no user."""
    r = one_or_none(s, "select ai_off from tenant_ai_setting where tenant_id = :t", t=UUID(str(tenant_id)))
    return bool(r and r.ai_off)


def any_shared_company_off(s: ServiceSession, oem_org_id: UUID | str) -> bool:
    """True when any company that shares field data with this OEM turned AI off: their figures are then not sent to
    a model to be worded."""
    r = one_or_none(s, "select exists (select 1 from tenant_oem_share sh join tenant_ai_setting a "
                       "on a.tenant_id = sh.tenant_id where sh.oem_org_id = :o and a.ai_off) as off",
                    o=UUID(str(oem_org_id)))
    return bool(r and r.off)


__all__ = ["AiSetting", "any_shared_company_off", "get", "is_off", "put", "start_on"]
