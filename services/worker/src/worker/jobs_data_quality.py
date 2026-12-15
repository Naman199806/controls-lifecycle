"""Data-quality watch (brief 214): a signal frozen during production tells the Controls team, once.

scan_data_quality  Every few minutes, for every line with a live connection turned on, read the last hours of its
                   mapped signals and run the fixed rules in ``rules.data_quality``. A good count or speed that went
                   quiet (or kept repeating one number) while its machine was running raises ONE in-app notification
                   to the plant's Controls team (200). The notification's dedupe key carries when the freeze began, so
                   checking again a minute later says nothing more, and a later freeze is a new notification.

Deterministic, no LLM. Read-only toward plant systems: it reads stored values and writes a notification. One failing
line is logged and skipped, never the whole run.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from uuid import UUID

from worker import logs
from worker.app import app
from worker.jobs import _store_engine, run_job

log = logging.getLogger("worker.data_quality")

WINDOW = timedelta(hours=6)
LOOKAHEAD = timedelta(minutes=10)


def frozen_to_notify(inputs: Any, now: datetime) -> list[tuple[Any, UUID, Optional[str]]]:
    """(finding, the connection that carries the signal, the machine's name) for each frozen-now-in-production signal."""
    from rules import data_quality as dq

    a = dq.assess_inputs(inputs, start=now - WINDOW, end=now, now=now)
    where = {m.address: m for m in inputs.signals}
    out = []
    for f in dq.frozen_alerts(a.findings):
        m = where.get(f.address)
        if m is not None:
            out.append((f, m.connection_id, m.machine_name))
    return out


def scan_line(s: Any, line_id: UUID, now: datetime, *, store: Any = None) -> dict[str, int]:
    """One line, inside the caller's tenant session. Returns what it found and what it told people."""
    from rules import data_quality as dq

    if store is None:
        from store import data_quality as store
    inputs = store.line_inputs(s, line_id, now - WINDOW, now + LOOKAHEAD)
    found = frozen_to_notify(inputs, now)
    told = 0
    for f, connection_id, machine in found:
        if store.notify_frozen(s, line_id=line_id, line_name=inputs.line_name, plant_id=inputs.plant_id,
                               connection_id=connection_id, finding_key=f.key, machine_name=machine,
                               role_label=dq.ROLE_LABELS.get(f.role, "signal"), since=f.start):
            told += 1
    return {"frozen": len(found), "notified": told}


def scan_all(engine, *, now: Optional[datetime] = None, scan: Callable[..., dict[str, int]] = scan_line
             ) -> dict[str, int]:
    from store import data_quality, service_session, tenant_session

    now = now or datetime.now(timezone.utc)
    with service_session(engine) as ss:
        lines = data_quality.monitored_lines(ss)
    total = {"lines": 0, "failed": 0, "frozen": 0, "notified": 0}
    for tenant_id, line_id, admin_id in lines:
        try:
            with tenant_session(engine, tenant_id, admin_id) as s:
                r = scan(s, line_id, now)
        except Exception as exc:  # noqa: BLE001  one line must not stop the others
            total["failed"] += 1
            logs.log_event("data_quality_scan_failed", logging.ERROR, error_class=type(exc).__name__,
                           tenant_id=str(tenant_id), line_id=str(line_id))
            continue
        total["lines"] += 1
        total["frozen"] += r["frozen"]
        total["notified"] += r["notified"]
        if r["notified"]:
            logs.log_event("data_quality_frozen_notified", tenant_id=str(tenant_id), line_id=str(line_id),
                           count=r["notified"])
    return total


@app.task(bind=True, name="worker.scan_data_quality", acks_late=True)
def scan_data_quality(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "scan_data_quality", job_id, request_id, "all", lambda: scan_all(_store_engine()))
