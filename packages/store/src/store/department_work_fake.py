"""In-memory stand-in for ``store.department_work.work_counts`` (docs/org-contract.md), for briefs that read it
before they have a database. Synthetic data only."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from .department_work import check_department, summarise


class FakeDepartmentWork:
    """``items`` are {department_key, plant_id, kind_key, created_at, due_at, closed_at}; ``causes`` are minutes keyed
    by (department_key, plant_id)."""

    def __init__(self, items: Sequence[Mapping[str, Any]] = (), causes: Optional[Mapping[tuple[str, Any], float]] = None):
        self.items = list(items)
        self.causes = dict(causes or {})

    def work_counts(self, department_key: str, plant_id: Any, since: datetime, *,
                    now: Optional[datetime] = None) -> dict[str, Any]:
        check_department(department_key)
        mine = [i for i in self.items if i["department_key"] == department_key and i["plant_id"] == plant_id]
        return {"department_key": department_key, **summarise(mine, since, now or datetime.now(timezone.utc)),
                "cause_minutes": self.causes.get((department_key, plant_id), 0.0)}
