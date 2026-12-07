"""Plant repository."""
from __future__ import annotations

from uuid import UUID

from ._sql import one_or_none, paged_by_id
from .errors import StoreNotFound
from .models import Plant
from .pagination import Page
from .session import TenantSession

_SELECT = "select id, name from plant"


def _map(r) -> Plant:
    return Plant(id=r.id, name=r.name)


def create(s: TenantSession, name: str) -> Plant:
    r = one_or_none(s, "insert into plant (tenant_id, name) values (:t, :n) returning id, name",
                    t=s.tenant_id, n=name)
    return _map(r)


def get(s: TenantSession, plant_id: UUID) -> Plant:
    r = one_or_none(s, _SELECT + " where id = :id", id=plant_id)
    if r is None:
        raise StoreNotFound(f"plant {plant_id} not found", details={"table": "plant", "id": str(plant_id)})
    return _map(r)


def list(s: TenantSession, cursor: str | None = None, limit: int | None = None) -> Page[Plant]:  # noqa: A001
    return paged_by_id(s, "plant", _SELECT, [], {}, cursor, limit, _map)
