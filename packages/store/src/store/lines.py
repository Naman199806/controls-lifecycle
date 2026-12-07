"""Line repository."""
from __future__ import annotations

from uuid import UUID

from ._sql import one_or_none, paged_by_id, require_visible
from .errors import StoreNotFound
from .models import Line
from .pagination import Page
from .session import TenantSession

_SELECT = "select id, plant_id, name from line"


def _map(r) -> Line:
    return Line(id=r.id, plant_id=r.plant_id, name=r.name)


def create(s: TenantSession, plant_id: UUID, name: str) -> Line:
    require_visible(s, "plant", plant_id)
    r = one_or_none(s, "insert into line (tenant_id, plant_id, name) values (:t, :p, :n) "
                       "returning id, plant_id, name", t=s.tenant_id, p=plant_id, n=name)
    return _map(r)


def get(s: TenantSession, line_id: UUID) -> Line:
    r = one_or_none(s, _SELECT + " where id = :id", id=line_id)
    if r is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    return _map(r)


def list(s: TenantSession, plant_id: UUID | None = None,  # noqa: A001
         cursor: str | None = None, limit: int | None = None) -> Page[Line]:
    where, params = ([], {}) if plant_id is None else (["plant_id = :p"], {"p": plant_id})
    return paged_by_id(s, "line", _SELECT, where, params, cursor, limit, _map)
