"""Submit jobs and read their status. Used by the API; the worker executes them.

The API never imports worker code: jobs are sent to the queue by task name ("worker.<kind>").
Tests and single-process dev can install a local dispatcher with `set_dispatcher`.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Optional

from jobqueue.status import JobStatus, _now, get_store, uuid7

KINDS = ("ingest_file", "ingest_into_machine", "extract_nameplate", "refresh_lifecycle",
         "refresh_lifecycle_into_review", "import_work_orders", "scan_alerts", "send_alert_digest",
         "import_assets", "extract_manual_parts", "extract_fault_codes", "sync_cmms", "build_cad_part", "match_bulletins", "sync_partner", "evaluate_alert_rules",
         "send_cockpit_digest", "chat_answer", "run_suggestions",
         "tenant_export", "convert_machine_model", "import_layout", "read_manual_scans")

Dispatcher = Callable[[str, dict[str, Any]], None]
_dispatcher: Optional[Dispatcher] = None
_producer = None


def set_dispatcher(fn: Optional[Dispatcher]) -> None:
    """Override how jobs are sent (None restores the Celery producer)."""
    global _dispatcher
    _dispatcher = fn


def _celery_dispatch(kind: str, kwargs: dict[str, Any]) -> None:
    global _producer
    if _producer is None:
        from celery import Celery

        url = os.environ.get("REDIS_URL", "memory://")
        _producer = Celery("jobqueue-producer", broker=url)
        _producer.conf.update(task_serializer="json", accept_content=["json"])
    _producer.send_task(f"worker.{kind}", kwargs=kwargs)


def submit(kind: str, params: dict[str, Any], *, request_id: str, tenant_id: str,
           idempotency_key: Optional[str] = None) -> str:
    """Create a queued JobStatus and send the task. Same idempotency key -> same job id (24 h)."""
    if kind not in KINDS:
        raise ValueError(f"unknown job kind {kind!r}")
    store = get_store()
    job_id = uuid7()
    if idempotency_key:
        owner = store.claim_idempotency(tenant_id, idempotency_key, job_id)
        if owner != job_id:
            return owner
    now = _now()
    store.put(JobStatus(job_id=job_id, state="queued", request_id=request_id, created_at=now,
                        updated_at=now, kind=kind, tenant_id=tenant_id))
    kwargs = {**params, "request_id": request_id, "tenant_id": tenant_id, "job_id": job_id}
    (_dispatcher or _celery_dispatch)(kind, kwargs)
    return job_id


def get_status(job_id: str, tenant_id: str) -> Optional[JobStatus]:
    """Status for this tenant's job, or None (other tenants' jobs are invisible)."""
    s = get_store().get(job_id)
    return s if s and s.tenant_id == tenant_id else None
