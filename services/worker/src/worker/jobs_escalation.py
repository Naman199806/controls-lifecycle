"""Escalation of unaccepted tickets (brief 203): every minute, plant by plant.

escalate_tickets  For every plant with a high or urgent ticket that was routed and nobody accepted, call
                  ``store.routing.escalate_due``: it moves the item to the backup, then the lead, then the line owner once
                  each window (the plant's escalation minutes) has passed, writes a history line on the ticket and an
                  in-app notice for the person. Safe to run twice, or overlapping: an item moves up only when its next
                  level is due, and a plant is worked by one run at a time (advisory lock). Nothing is sent by email, SMS
                  or chat from here, and nothing is written to a plant system. No LLM: it is a deterministic rule.

Run it every minute from beat. One failing plant is logged and skipped, never the whole run.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from worker import logs
from worker.app import app
from worker.jobs import _store_engine, run_job

log = logging.getLogger("worker.escalation")


def escalate_all(engine, *, now: Optional[datetime] = None) -> dict[str, int]:
    from store import routing, service_session, tenant_session

    now = now or datetime.now(timezone.utc)
    with service_session(engine) as ss:
        plants = routing.escalation_plants(ss)
    total = {"plants": 0, "skipped": 0, "failed": 0, "escalated": 0}
    for tenant_id, plant_id, admin_id in plants:
        try:
            with tenant_session(engine, tenant_id, admin_id) as s:
                moved = routing.escalate_plant(s, plant_id, now=now)
        except Exception as exc:  # noqa: BLE001  one plant must not stop the others
            total["failed"] += 1
            logs.log_event("escalation_failed", logging.ERROR, error_class=type(exc).__name__, tenant_id=str(tenant_id), plant_id=str(plant_id))
            continue
        if moved is None:
            total["skipped"] += 1
            continue
        total["plants"] += 1
        total["escalated"] += len(moved)
        if moved:
            logs.log_event("tickets_escalated", tenant_id=str(tenant_id), plant_id=str(plant_id), count=len(moved))
    return total


@app.task(bind=True, name="worker.escalate_tickets", acks_late=True)
def escalate_tickets(self, request_id: str = "beat", job_id: Optional[str] = None) -> dict:
    return run_job(self, "escalate_tickets", job_id, request_id, "all", lambda: escalate_all(_store_engine()))
