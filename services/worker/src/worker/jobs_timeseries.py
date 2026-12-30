"""Tag readings that stay fast (brief 293).

ts_refresh_rollups   Every minute, per tenant with tags: bring the minute and hour rollups up to date, so KPIs and charts
                     read rollups and touch raw only for the last hour. Running it again changes nothing.
store_changeovers    Hourly: store the changeovers found in live values that can no longer change (brief 380).
ts_maintenance       Daily: create the next days' partitions, then apply each tenant's retention (raw 30 days, minute data
                     13 months, hourly kept, unless the tenant set otherwise). The raw setting also covers values read
                     over live connections (brief 376); a "test on one machine" nobody opened is judged and kept first.

One failing tenant is logged and skipped, never the whole run. Read-only toward plant systems.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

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


def settle_machine_tests(engine, tenant_id: UUID, connection_id: UUID, line: datetime, *,
                         now: Optional[datetime] = None) -> int:
    """Keep the result of every run of this connection whose values are about to be removed (brief 376). The same rules
    and reads as the API's (``rules.machine_test``)."""
    from rules import machine_test as mt
    from rules import source_clock as sck
    from store import connections, machine_tests, service_session, source_clock, source_identity

    t_now = now or datetime.now(timezone.utc)
    with service_session(engine) as s:
        runs = machine_tests.unkept(s, connection_id, line)
        for run in runs:
            conn = connections.get(s, run.connection_id)
            name, sample = machine_tests.about_machine(s, run.machine_id, conn.line_id)
            fix = sck.of(source_clock.active(s, conn.id))
            who = source_identity.get(s, conn.id)
            said = None if who is None else who.identity
            obs = mt.observe(connections, machine_tests, s, conn, run.machine_id, run.started_at,
                             mt.judged_end(run, t_now), fix)
            body = mt.report_body(run, conn, machine_name=name,
                                  source=mt.source_of_run(run.source, mt.what_it_is(conn, sample=sample, identity=said)), obs=obs,
                                  corrected=fix is not None, taps=machine_tests.taps(s, run.id), now=t_now, identity=said)
            kept = json.loads(json.dumps(body, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v)))
            machine_tests.keep_result(s, run.id, kept, t_now)
    return len(runs)


CHANGEOVER_SECONDS = 90.0                 # per run; a first run over months of values carries on the next hour


def store_changeovers(engine, *, now: Optional[datetime] = None, seconds: float = CHANGEOVER_SECONDS) -> dict[str, int]:
    """Store the changeovers of every line that can no longer change (brief 380), a day per transaction. The first run
    for a line works out what the raw values still show."""
    from rules import changeover_store
    from store import changeovers, service_session

    t_now = now or datetime.now(timezone.utc)
    began = time.monotonic()
    done = {"lines": 0, "steps": 0, "failed": 0, "left": 0}
    with service_session(engine) as s:
        todo = changeovers.found_targets(s)
    while todo and time.monotonic() - began < seconds:
        later = []
        for tenant_id, line_id in todo:                   # in turns: one long history never holds back the others
            if time.monotonic() - began >= seconds:
                later.append((tenant_id, line_id))
                continue
            try:
                with service_session(engine) as s:
                    more = changeover_store.step(changeovers, s, tenant_id, line_id, t_now)
            except Exception as exc:  # noqa: BLE001  one company must not stop the others
                done["failed"] += 1
                logs.log_event("changeover_store_failed", logging.ERROR, error_class=type(exc).__name__,
                               tenant_id=str(tenant_id))
                continue
            done["steps"] += 1
            if more:
                later.append((tenant_id, line_id))
            else:
                done["lines"] += 1
        todo = later
    done["left"] = len(todo)
    return done


def settle_changeovers(engine, tenant_id: UUID, connection_id: UUID, line: datetime, *,
                       now: Optional[datetime] = None) -> None:
    """Before this connection's values older than `line` go: work out and store what is found in them."""
    from rules import changeover_store
    from store import changeovers, service_session

    t_now = now or datetime.now(timezone.utc)
    with service_session(engine) as s:
        for line_id in changeovers.lines_of(s, connection_id):
            changeover_store.settle(changeovers, s, tenant_id, line_id, line, t_now)


def maintain(engine, *, now: Optional[datetime] = None) -> dict[str, Any]:
    from store import service_session
    from store import timeseries as ts

    with service_session(engine) as ss:
        made = ts.ensure_ahead(ss, now=now)
    done = ts.apply_retention(engine, now=now)
    def settle(tenant_id: UUID, connection_id: UUID, line: datetime) -> None:    # a failure keeps the values
        settle_machine_tests(engine, tenant_id, connection_id, line, now=now)
        settle_changeovers(engine, tenant_id, connection_id, line, now=now)

    done.update(ts.apply_live_retention(engine, now=now, settle=settle))
    logs.log_event("ts_maintenance", partitions_created=made, **{k: v for k, v in done.items()})
    return {"partitions_created": made, **done}


@app.task(bind=True, name="worker.ts_refresh_rollups", acks_late=True)
def ts_refresh_rollups(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "ts_refresh_rollups", job_id, request_id, "all", lambda: refresh_all(_store_engine()))


@app.task(bind=True, name="worker.store_changeovers", acks_late=True)
def store_changeovers_task(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "store_changeovers", job_id, request_id, "all", lambda: store_changeovers(_store_engine()))


@app.task(bind=True, name="worker.ts_maintenance", acks_late=True)
def ts_maintenance(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "ts_maintenance", job_id, request_id, "all", lambda: maintain(_store_engine()))
