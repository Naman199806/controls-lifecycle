"""The KPI library on a schedule (brief 224): recompute every company's KPI values per owner, per day and per week.

refresh_kpi_values   Hourly. One tenant at a time, in its own tenant session; one failing company is logged and
                     skipped, never the whole run. Running it again gives the same rows.

Fixed formulas (``rules.kpi_library``), no LLM. Read-only toward plant systems.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from worker import logs
from worker.app import app
from worker.jobs import _store_engine, run_job


def refresh_tenant(s: Any, now: datetime) -> int:
    from rules import kpi_library
    from store import kpi_values

    return kpi_library.refresh(s, store=kpi_values, now=now, goals=kpi_values.goal_statuses(s),
                               work_counts=kpi_values.work_counts(s))


def refresh_all(engine, *, now: Optional[datetime] = None,
                refresh: Callable[[Any, datetime], int] = refresh_tenant) -> dict[str, int]:
    from store import kpi_values, service_session, tenant_session

    now = now or datetime.now(timezone.utc)
    with service_session(engine) as ss:
        targets = kpi_values.targets(ss)
    total = {"tenants": 0, "failed": 0, "values": 0}
    for tenant_id, admin_id in targets:
        try:
            with tenant_session(engine, tenant_id, admin_id) as s:
                n = refresh(s, now)
        except Exception as exc:  # noqa: BLE001  one company must not stop the others
            total["failed"] += 1
            logs.log_event("kpi_library_refresh_failed", logging.ERROR, error_class=type(exc).__name__,
                           tenant_id=str(tenant_id))
            continue
        total["tenants"] += 1
        total["values"] += n
    return total


@app.task(bind=True, name="worker.refresh_kpi_values", acks_late=True)
def refresh_kpi_values(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "refresh_kpi_values", job_id, request_id, "all", lambda: refresh_all(_store_engine()))
