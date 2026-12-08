"""Nightly service-bulletin match (brief 108).

match_bulletins     One company: copy the OEM bulletins published for its machines, then match every bulletin
                    to its machines (same OEM and model, or a device with an affected part number) and raise one
                    alert per new match ("Bulletin: firmware 2.1 fixes fault F214"). Deterministic and idempotent:
                    a rerun raises nothing new. No LLM anywhere.
nightly_bulletins   Beat entry point: every company, one at a time, as an owner. One company failing is logged
                    and skipped; the others still run.

The matching rule is ``store.bulletins.find_matches``. A bulletin is something to read; nothing here says a part is
compatible or safe to install, and nothing writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

from worker import logs
from worker.app import app
from worker.jobs import _store_engine, run_job

JOB_KIND = "match_bulletins"


def match(s) -> dict:
    """One run inside an open tenant session. Counts only: no customer data in the result."""
    import store.bulletins as bulletins

    run = bulletins.run_match(s)
    by_reason: dict[str, int] = {}
    for m in run.created:
        by_reason[m.matched_on] = by_reason.get(m.matched_on, 0) + 1
    return {"synced_from_oem": run.synced, "bulletins": run.bulletins, "machines": run.machines,
            "alerts_created": len(run.created), "by_reason": by_reason,
            "machines_alerted": len({str(m.machine_id) for m in run.created})}


@app.task(bind=True, name="worker.match_bulletins", acks_late=True)
def match_bulletins(self, user_id: str, request_id: str, tenant_id: str, job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        import store

        with store.tenant_session(_store_engine(), tenant_id, user_id) as s:
            return match(s)
    return run_job(self, JOB_KIND, job_id, request_id, tenant_id, work)


def nightly_run(engine, *, targets: Optional[Iterable] = None) -> dict:
    """Every company (``store.alerts.schedule_targets``: one owner each), one transaction per company."""
    import store
    import store.alerts as alerts

    if targets is None:
        with store.service_session(engine) as svc:
            targets = alerts.schedule_targets(svc)
    done = failed = created = 0
    for t in targets:
        try:
            with store.tenant_session(engine, t.tenant_id, t.user_id) as s:
                created += match(s)["alerts_created"]
            done += 1
        except Exception as exc:  # noqa: BLE001 - one company never blocks the rest
            failed += 1
            logs.log_event("bulletin_match_failed", logging.ERROR, error_class=type(exc).__name__,
                           tenant_id=str(t.tenant_id))
    logs.log_event("bulletin_match_nightly", logging.INFO, tenants=done, failed=failed, alerts_created=created)
    return {"tenants": done, "failed": failed, "alerts_created": created}


@app.task(name="worker.nightly_bulletins", acks_late=True)
def nightly_bulletins() -> dict:
    """Beat entry point (see the PR's integration notes for the schedule)."""
    return nightly_run(_store_engine())


__all__ = ["JOB_KIND", "match", "match_bulletins", "nightly_bulletins", "nightly_run"]
