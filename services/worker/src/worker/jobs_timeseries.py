"""Tag readings that stay fast (brief 293).

ts_refresh_rollups   Every minute, per tenant with tags: bring the minute and hour rollups up to date, so KPIs and charts
                     read rollups and touch raw only for the last hour. Running it again changes nothing.
ts_maintenance       Daily: create the next days' partitions, then apply each tenant's retention (raw 30 days, minute data
                     13 months, hourly kept, unless the tenant set otherwise).

One failing tenant is logged and skipped, never the whole run. Read-only toward plant systems.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from worker import logs
from worker.app import app
from worker.jobs import _store_engine, run_job

log = logging.getLogger("worker.timeseries")


def refresh_all(engine, *, now: Optional[datetime] = None) -> dict[str, int]:
    from store import service_session, tenant_session
    from store import timeseries as ts

    with service_session(engine) as ss:
        targets = ts.refresh_targets(ss)
    total = {"tenants": 0, "failed": 0, "minute_rows": 0}
    for tenant_id, user_id in targets:
        try:
            with tenant_session(engine, tenant_id, user_id) as s:
                r = ts.refresh_rollups(s, now=now)
        except Exception as exc:  # noqa: BLE001  one tenant must not stop the others
            total["failed"] += 1
            logs.log_event("ts_refresh_failed", logging.ERROR, error_class=type(exc).__name__, tenant_id=str(tenant_id))
            continue
        total["tenants"] += 1
        total["minute_rows"] += r.minute_rows
    return total


def maintain(engine, *, now: Optional[datetime] = None) -> dict[str, Any]:
    from store import service_session
    from store import timeseries as ts

    with service_session(engine) as ss:
        made = ts.ensure_ahead(ss, now=now)
    with service_session(engine) as ss:
        done = ts.apply_retention(ss, now=now)
    logs.log_event("ts_maintenance", partitions_created=made, **{k: v for k, v in done.items()})
    return {"partitions_created": made, **done}


@app.task(bind=True, name="worker.ts_refresh_rollups", acks_late=True)
def ts_refresh_rollups(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "ts_refresh_rollups", job_id, request_id, "all", lambda: refresh_all(_store_engine()))


@app.task(bind=True, name="worker.ts_maintenance", acks_late=True)
def ts_maintenance(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "ts_maintenance", job_id, request_id, "all", lambda: maintain(_store_engine()))
