"""Machine repository."""
from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from ._sql import one_or_none, paged_by_id, require_visible
from .errors import StoreNotFound
from .models import Machine
from .pagination import Page
from .session import TenantSession

_COLS = "id, line_id, name, criticality, downtime_cost_per_hour"
_SELECT = f"select {_COLS} from machine"


def _map(r) -> Machine:
    return Machine(id=r.id, line_id=r.line_id, name=r.name, criticality=r.criticality,
                   downtime_cost_per_hour=r.downtime_cost_per_hour)


def create(s: TenantSession, line_id: UUID, name: str, *, criticality: int | None = None,
           downtime_cost_per_hour: Decimal | None = None) -> Machine:
    require_visible(s, "line", line_id)
    r = one_or_none(
        s,
        "insert into machine (tenant_id, line_id, name, criticality, downtime_cost_per_hour) "
        f"values (:t, :l, :n, :c, :d) returning {_COLS}",
        t=s.tenant_id, l=line_id, n=name, c=criticality, d=downtime_cost_per_hour,
    )
    return _map(r)


def get(s: TenantSession, machine_id: UUID) -> Machine:
    r = one_or_none(s, _SELECT + " where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return _map(r)


def list(s: TenantSession, line_id: UUID | None = None,  # noqa: A001
         cursor: str | None = None, limit: int | None = None) -> Page[Machine]:
    where, params = ([], {}) if line_id is None else (["line_id = :l"], {"l": line_id})
    return paged_by_id(s, "machine", _SELECT, where, params, cursor, limit, _map)
