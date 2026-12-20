"""SCIM-style deprovisioning (brief 276): the identity provider says a person is gone, access ends.

Written through the service role by the SCIM endpoint only. A revoked person stays a row in ``tenant_member`` (so
their work history keeps its author) but ``is_active`` is false and the API refuses their tokens within minutes.
The last owner of a company cannot be deprovisioned (the company would be orphaned): that is a 409.
"""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidTransition
from .session import ServiceSession


@dataclass(frozen=True)
class ScimUser:
    user_id: UUID
    email: str | None
    role: str
    active: bool


def _u(v: UUID | str) -> UUID:
    return UUID(str(v))


def is_active(s: ServiceSession, tenant_id: UUID | str, user_id: UUID | str) -> bool:
    """True when the person is a member of the company and has not been deprovisioned."""
    r = one_or_none(s, "select (exists (select 1 from tenant_member where tenant_id = :t and user_id = :u) "
                       "and not exists (select 1 from tenant_access_revocation where tenant_id = :t and user_id = :u))"
                       " as ok", t=_u(tenant_id), u=_u(user_id))
    return bool(r.ok)


def get(s: ServiceSession, tenant_id: UUID | str, user_id: UUID | str) -> ScimUser | None:
    r = one_or_none(s, "select m.user_id, m.role, u.email, "
                       "not exists (select 1 from tenant_access_revocation v where v.tenant_id = m.tenant_id "
                       "and v.user_id = m.user_id) as active "
                       "from tenant_member m left join auth.users u on u.id = m.user_id "
                       "where m.tenant_id = :t and m.user_id = :u", t=_u(tenant_id), u=_u(user_id))
    return ScimUser(r.user_id, r.email, r.role, bool(r.active)) if r else None


def find_by_email(s: ServiceSession, tenant_id: UUID | str, email: str) -> list[ScimUser]:
    got = rows(s, "select m.user_id, m.role, u.email, "
                  "not exists (select 1 from tenant_access_revocation v where v.tenant_id = m.tenant_id "
                  "and v.user_id = m.user_id) as active "
                  "from tenant_member m join auth.users u on u.id = m.user_id "
                  "where m.tenant_id = :t and lower(u.email) = lower(:e) limit 5", t=_u(tenant_id), e=email.strip())
    return [ScimUser(r.user_id, r.email, r.role, bool(r.active)) for r in got]


def deactivate(s: ServiceSession, tenant_id: UUID | str, user_id: UUID | str, *, source: str = "scim") -> bool:
    """Revoke access. Idempotent; returns False when the person is not a member. Refuses the last active owner."""
    t, u = _tenant_user(tenant_id, user_id)
    me = get(s, t, u)
    if me is None:
        return False
    if me.role == "owner" and me.active:
        left = one_or_none(s, "select count(*) as n from tenant_member m where m.tenant_id = :t and m.role = 'owner' "
                              "and m.user_id <> :u and not exists (select 1 from tenant_access_revocation v "
                              "where v.tenant_id = m.tenant_id and v.user_id = m.user_id)", t=t, u=u)
        if left.n == 0:
            raise StoreInvalidTransition("cannot deprovision the last owner of a company; make another person an "
                                         "owner first")
    execute(s, "insert into tenant_access_revocation (tenant_id, user_id, source) values (:t, :u, :src) "
               "on conflict do nothing", t=t, u=u, src=source)
    return True


def reactivate(s: ServiceSession, tenant_id: UUID | str, user_id: UUID | str) -> bool:
    t, u = _tenant_user(tenant_id, user_id)
    if get(s, t, u) is None:
        return False
    execute(s, "delete from tenant_access_revocation where tenant_id = :t and user_id = :u", t=t, u=u)
    return True


def _tenant_user(t: UUID | str, u: UUID | str) -> tuple[UUID, UUID]:
    return _u(t), _u(u)


__all__ = ["ScimUser", "deactivate", "find_by_email", "get", "is_active", "reactivate"]
