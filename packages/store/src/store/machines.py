"""Machine repository.

Every machine has a category from the equipment taxonomy (``data/taxonomy/equipment.yml``):
PLC cells, robots, compressors, CNC machines, torque tools, instruments... ``MACHINE_CATEGORIES``
must match that file and the CHECK constraint in migration 0015 (tests check both).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any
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


MAX_NAME = 200
MAX_OEM_MODEL = 200

_COLS = "id, line_id, name, criticality, downtime_cost_per_hour, category, oem, model"
_SELECT = f"select {_COLS} from machine"


class _Unset:
    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _Unset()   # "leave this field as it is" in update()


def _map(r) -> Machine:
    return Machine(id=r.id, line_id=r.line_id, name=r.name, criticality=r.criticality,
                   downtime_cost_per_hour=r.downtime_cost_per_hour, category=r.category or "other",
                   oem=r.oem, model=r.model)


def _opt_text(value: str | None, field_name: str, limit: int = MAX_OEM_MODEL) -> str | None:
    """Trimmed text, None for blank; StoreInvalidInput when longer than ``limit``."""
    if value is None:
        return None
    v = str(value).strip()
    if len(v) > limit:
        raise StoreInvalidInput(f"{field_name} is longer than {limit} characters",
                                details={"field": field_name, "limit": limit})
    return v or None


def _name(value: str) -> str:
    v = _opt_text(value, "name", MAX_NAME)
    if v is None:
        raise StoreInvalidInput("name is required", details={"field": "name"})
    return v


def create(s: TenantSession, line_id: UUID, name: str, *, criticality: int | None = None,
           downtime_cost_per_hour: Decimal | None = None, category: str | None = None,
           oem: str | None = None, model: str | None = None) -> Machine:
    """Create a machine. ``category`` defaults to the column default (``other``)."""
    cat = None if category is None else normalize_category(category)
    o, mo = _opt_text(oem, "oem"), _opt_text(model, "model")
    require_visible(s, "line", line_id)
    r = one_or_none(
        s,
        "insert into machine (tenant_id, line_id, name, criticality, downtime_cost_per_hour, category, oem, model) "
        f"values (:t, :l, :n, :c, :d, coalesce(:cat, 'other'), :o, :mo) returning {_COLS}",
        t=s.tenant_id, l=line_id, n=name, c=criticality, d=downtime_cost_per_hour, cat=cat, o=o, mo=mo,
    )
    return _map(r)


def update(s: TenantSession, machine_id: UUID, *, name: Any = UNSET, criticality: Any = UNSET,
           downtime_cost_per_hour: Any = UNSET, category: Any = UNSET, oem: Any = UNSET,
           model: Any = UNSET) -> Machine:
    """Change the named fields of a machine; the others keep their value. ``None`` clears an optional field.

    ``name`` and ``category`` cannot be cleared. Another tenant's machine: StoreNotFound (RLS).
    """
    sets: dict[str, Any] = {}
    if name is not UNSET:
        sets["name"] = _name(name)
    if criticality is not UNSET:
        if criticality is not None and (not isinstance(criticality, int) or not 1 <= criticality <= 5):
            raise StoreInvalidInput("criticality must be 1-5", details={"field": "criticality"})
        sets["criticality"] = criticality
    if downtime_cost_per_hour is not UNSET:
        if downtime_cost_per_hour is not None and downtime_cost_per_hour < 0:
            raise StoreInvalidInput("downtime_cost_per_hour must be >= 0", details={"field": "downtime_cost_per_hour"})
        sets["downtime_cost_per_hour"] = downtime_cost_per_hour
    if category is not UNSET:
        if category is None:
            raise StoreInvalidInput("category cannot be cleared; use 'other'", details={"field": "category"})
        sets["category"] = normalize_category(category)
    if oem is not UNSET:
        sets["oem"] = _opt_text(oem, "oem")
    if model is not UNSET:
        sets["model"] = _opt_text(model, "model")
    if not sets:
        return get(s, machine_id)
    assignments = ", ".join(f"{k} = :{k}" for k in sets)   # keys are the fixed names above, never input
    r = one_or_none(s, f"update machine set {assignments} where id = :id returning {_COLS}", id=machine_id, **sets)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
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
