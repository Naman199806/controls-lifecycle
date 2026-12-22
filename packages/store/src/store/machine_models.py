"""The 3D model of a machine (brief 314): one row per machine, the files in the document store.

``state`` and ``source_*`` describe the latest upload; ``lods`` the latest conversion that worked. A conversion
result is recorded only while its source is still the latest upload.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreNotFound
from .session import TenantSession

_SELECT = ("select machine_id, file_name, source_ref, source_sha256, source_bytes, state, error_code, error, job_id, "
           "lods, size_mm, built_at, uploaded_at, turn_deg, "
           "tip_x_deg, tip_z_deg from machine_model")


@dataclass(frozen=True)
class MachineModel:
    machine_id: UUID
    file_name: str
    source_ref: str
    source_sha256: str
    source_bytes: int
    state: str
    error_code: Optional[str]
    error: Optional[str]
    job_id: Optional[str]
    lods: list[dict[str, Any]] = field(default_factory=list)   # [{ref, bytes, triangles}], finest first
    size_mm: Optional[list[float]] = None
    built_at: Optional[datetime] = None
    uploaded_at: Optional[datetime] = None
    turn_deg: int = 0
    tip_x_deg: int = 0
    tip_z_deg: int = 0


def _model(r: Any) -> MachineModel:
    return MachineModel(**r._mapping)


def set_upload(s: TenantSession, machine_id: UUID, *, file_name: str, source_ref: str, sha256: str, size: int) -> None:
    require_visible(s, "machine", machine_id)
    execute(s, """insert into machine_model
                    (tenant_id, machine_id, file_name, source_ref, source_sha256, source_bytes, uploaded_by)
                  values (:t, :m, :name, :ref, :sha, :size, :u)
                  on conflict (tenant_id, machine_id) do update set
                    file_name = excluded.file_name, source_ref = excluded.source_ref,
                    source_sha256 = excluded.source_sha256, source_bytes = excluded.source_bytes,
                    uploaded_by = excluded.uploaded_by, uploaded_at = now(),
                    state = 'queued', error_code = null, error = null, job_id = null""",
            t=s.tenant_id, m=machine_id, name=file_name[:200], ref=source_ref, sha=sha256, size=size, u=s.user_id)


def set_tip(s: TenantSession, machine_id: UUID, tip_x_deg: int, tip_z_deg: int) -> None:
    """Stands a model exported on its side up (brief 324). A later upload keeps it."""
    if execute(s, "update machine_model set tip_x_deg = :x, tip_z_deg = :z where machine_id = :m",
               x=tip_x_deg, z=tip_z_deg, m=machine_id) == 0:
        raise StoreNotFound("This machine has no 3D model", details={"table": "machine_model", "id": str(machine_id)})


def set_job(s: TenantSession, machine_id: UUID, job_id: str) -> None:
    execute(s, "update machine_model set job_id = :j where machine_id = :m", j=job_id, m=machine_id)


def set_turn(s: TenantSession, machine_id: UUID, turn_deg: int) -> None:
    """Which way the model faces. A later upload keeps it."""
    if execute(s, "update machine_model set turn_deg = :d where machine_id = :m", d=turn_deg, m=machine_id) == 0:
        raise StoreNotFound("This machine has no 3D model", details={"table": "machine_model", "id": str(machine_id)})


def get(s: TenantSession, machine_id: UUID) -> MachineModel:
    row = one_or_none(s, f"{_SELECT} where machine_id = :m", m=machine_id)
    if row is None:
        raise StoreNotFound("This machine has no 3D model", details={"table": "machine_model", "id": str(machine_id)})
    return _model(row)


def list_all(s: TenantSession) -> list[MachineModel]:
    return [_model(r) for r in rows(s, f"{_SELECT} order by machine_id")]


def record_ready(s: TenantSession, machine_id: UUID, sha256: str, *, lods: list[dict[str, Any]],
                 size_mm: list[float]) -> bool:
    return execute(s, """update machine_model set state = 'ready', error_code = null, error = null,
                           lods = cast(:lods as jsonb), size_mm = cast(:size as jsonb), built_at = now()
                         where machine_id = :m and source_sha256 = :sha""",
                   m=machine_id, sha=sha256, lods=json.dumps(lods), size=json.dumps(size_mm)) == 1


def record_failed(s: TenantSession, machine_id: UUID, sha256: str, *, code: str, message: str) -> bool:
    return execute(s, """update machine_model set state = 'failed', error_code = :c, error = :e
                         where machine_id = :m and source_sha256 = :sha""",
                   m=machine_id, sha=sha256, c=code, e=message[:500]) == 1


def delete(s: TenantSession, machine_id: UUID) -> None:
    if execute(s, "delete from machine_model where machine_id = :m", m=machine_id) == 0:
        raise StoreNotFound("This machine has no 3D model", details={"table": "machine_model", "id": str(machine_id)})
