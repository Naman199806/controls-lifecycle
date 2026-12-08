"""Machine repository.

Every machine has a category from the equipment taxonomy (``data/taxonomy/equipment.yml``):
PLC cells, robots, compressors, CNC machines, torque tools, instruments... ``MACHINE_CATEGORIES``
must match that file and the CHECK constraint in migration 0015 (tests check both).
"""
from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from ._sql import one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .models import Machine
from .pagination import Page
from .session import TenantSession

MACHINE_CATEGORIES = frozenset({
    "plc_cell", "robot_cell", "vision_system", "motion_drive",
    "compressor", "pump", "hydraulic_unit", "pneumatics", "hvac_chiller", "boiler", "electrical_distribution",
    "cnc_machine", "servo_press", "injection_molding", "ultrasonic_welder", "welding", "powder_coating",
    "packaging", "conveyor", "material_handling",
    "power_tools", "test_measurement", "lab_instrument", "other",
})


def normalize_category(category: str) -> str:
    """The taxonomy key for ``category`` (trimmed, lower case), or StoreInvalidInput."""
    c = (category or "").strip().lower()
    if c not in MACHINE_CATEGORIES:
        raise StoreInvalidInput(f"unknown machine category {category!r}",
                                details={"field": "category", "allowed": sorted(MACHINE_CATEGORIES)})
    return c


_COLS = "id, line_id, name, criticality, downtime_cost_per_hour"
_SELECT = f"select {_COLS} from machine"


def _map(r) -> Machine:
    return Machine(id=r.id, line_id=r.line_id, name=r.name, criticality=r.criticality,
                   downtime_cost_per_hour=r.downtime_cost_per_hour)


def create(s: TenantSession, line_id: UUID, name: str, *, criticality: int | None = None,
           downtime_cost_per_hour: Decimal | None = None, category: str | None = None) -> Machine:
    """Create a machine. ``category`` defaults to the column default (``other``)."""
    cat = None if category is None else normalize_category(category)
    require_visible(s, "line", line_id)
    r = one_or_none(
        s,
        "insert into machine (tenant_id, line_id, name, criticality, downtime_cost_per_hour, category) "
        f"values (:t, :l, :n, :c, :d, coalesce(:cat, 'other')) returning {_COLS}",
        t=s.tenant_id, l=line_id, n=name, c=criticality, d=downtime_cost_per_hour, cat=cat,
    )
    return _map(r)


def category_of(s: TenantSession, machine_id: UUID) -> str:
    r = one_or_none(s, "select category from machine where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return r.category


def set_category(s: TenantSession, machine_id: UUID, category: str) -> str:
    cat = normalize_category(category)
    r = one_or_none(s, "update machine set category = :c where id = :id returning category", c=cat, id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return r.category


def category_counts(s: TenantSession, line_id: UUID | None = None) -> dict[str, int]:
    """Machines per category visible to the tenant (optionally on one line). Categories with none are left out."""
    where, params = ("", {}) if line_id is None else (" where line_id = :l", {"l": line_id})
    found = rows(s, f"select category, count(*) as n from machine{where} group by category order by category",
                 **params)
    return {r.category: int(r.n) for r in found}


def get(s: TenantSession, machine_id: UUID) -> Machine:
    r = one_or_none(s, _SELECT + " where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return _map(r)


def list(s: TenantSession, line_id: UUID | None = None,  # noqa: A001
         cursor: str | None = None, limit: int | None = None, *, category: str | None = None) -> Page[Machine]:
    cat = None if category is None else normalize_category(category)
    where, params = ([], {}) if line_id is None else (["line_id = :l"], {"l": line_id})
    if cat is not None:
        where.append("category = :cat")
        params["cat"] = cat
    return paged_by_id(s, "machine", _SELECT, where, params, cursor, limit, _map)
