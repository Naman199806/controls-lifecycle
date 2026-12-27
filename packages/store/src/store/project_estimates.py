"""The estimate an improvement project was kept with (brief 347). One per project, insert-only: a wrong estimate stays
beside what was measured. This module stores; the numbers came from rules.line_sim."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible
from .errors import StoreInvalidInput, StoreInvalidTransition
from .session import TenantSession


@dataclass(frozen=True)
class ProjectEstimate:
    project_id: UUID
    run_id: Optional[UUID]
    estimate: dict[str, Any]
    created_by: Optional[UUID]
    created_at: datetime


def get(s: TenantSession, project_id: UUID) -> Optional[ProjectEstimate]:
    """The project's estimate, or None when it has none (404 for a project the caller cannot see)."""
    require_visible(s, "project", project_id)
    r = one_or_none(s, "select project_id, run_id, estimate, created_by, created_at from project_estimate "
                       "where project_id = :p", p=project_id)
    if r is None:
        return None
    body = r.estimate if isinstance(r.estimate, dict) else json.loads(r.estimate)
    return ProjectEstimate(project_id=r.project_id, run_id=r.run_id, estimate=body, created_by=r.created_by,
                           created_at=r.created_at)


def add(s: TenantSession, project_id: UUID, run_id: UUID, estimate: dict[str, Any]) -> ProjectEstimate:
    """Keep the estimate with its project. Once: there is no replacing it."""
    if not isinstance(estimate, dict):
        raise StoreInvalidInput("the estimate must be an object", details={"field": "estimate"})
    require_visible(s, "sim_run", run_id)
    if get(s, project_id) is not None:
        raise StoreInvalidTransition("this project already has an estimate", details={"project": str(project_id)})
    execute(s, "insert into project_estimate (tenant_id, project_id, run_id, estimate, created_by) "
               "values (:t, :p, :r, cast(:e as jsonb), :u)",
            t=s.tenant_id, p=project_id, r=run_id, e=json.dumps(estimate), u=s.user_id)
    return get(s, project_id)  # type: ignore[return-value]


__all__ = ["ProjectEstimate", "add", "get"]
