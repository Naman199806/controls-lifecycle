"""The shape a person chose for a machine in the 3D view (brief 338): one row per machine, with who and when.

No row, or ``shape`` None, means the fixed rule in the web suggests one. The reads are bounded to one line.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID

from ._sql import execute, require_visible, rows
from .errors import StoreInvalidInput
from .session import TenantSession

SHAPES = ("filler", "press", "labeller", "robot", "cnc", "oven", "tank", "conveyor", "table", "gate", "case_packer",
          "palletizer", "wrapper", "cabinet", "generic", "block")
#: A line is far shorter than this; the 3D view asks for one line at a time.
MAX_PER_LINE = 1000

_SELECT = ("select m.id as machine_id, m.category, s.shape, s.set_by_name, s.set_at "
           "from machine m left join machine_shape s on s.machine_id = m.id")


@dataclass(frozen=True)
class MachineShape:
    machine_id: UUID
    category: str
    shape: Optional[str]
    set_by_name: Optional[str]
    set_at: Optional[datetime]


def _rows(s: TenantSession, where: str, **params) -> list[MachineShape]:
    return [MachineShape(**r._mapping) for r in rows(s, f"{_SELECT} where {where} order by m.id limit :n",
                                                     n=MAX_PER_LINE, **params)]


def list_line(s: TenantSession, machine_id: UUID) -> list[MachineShape]:
    """Every machine on the same line as ``machine_id``, with its type and the choice made for it, if any."""
    require_visible(s, "machine", machine_id)
    return _rows(s, "m.line_id = (select line_id from machine where id = :m)", m=machine_id)


def set_shape(s: TenantSession, machine_id: UUID, shape: Optional[str], *, fallback_name: Optional[str]) -> MachineShape:
    """Choose a machine's shape, or give it back to the rule with None. Keeps the person's name, else ``fallback_name``."""
    if shape is not None and shape not in SHAPES:
        raise StoreInvalidInput(f"unknown shape {shape!r}", details={"field": "shape", "allowed": list(SHAPES)})
    require_visible(s, "machine", machine_id)
    execute(s, """insert into machine_shape (tenant_id, machine_id, shape, set_by, set_by_name)
                  values (:t, :m, :shape, :u, coalesce(
                    (select display_name from tenant_member where tenant_id = :t and user_id = :u), :name))
                  on conflict (tenant_id, machine_id) do update set
                    shape = excluded.shape, set_by = excluded.set_by, set_by_name = excluded.set_by_name,
                    set_at = now()""",
            t=s.tenant_id, m=machine_id, shape=shape, u=s.user_id, name=(fallback_name or None) and fallback_name[:200])
    return _rows(s, "m.id = :m", m=machine_id)[0]


__all__ = ["MAX_PER_LINE", "SHAPES", "MachineShape", "list_line", "set_shape"]
