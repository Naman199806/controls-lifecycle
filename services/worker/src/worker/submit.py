"""Enqueue helpers the API calls: create a queued JobStatus, send the task, return the job id.
Duplicate submissions with the same idempotency_key (per tenant, 24 h) return the original job id."""
from __future__ import annotations

from typing import Any, Optional

from worker import jobs
from worker.status import JobStatus, _now, get_store, uuid7


def submit(kind: str, params: dict[str, Any], *, request_id: str, tenant_id: str,
           idempotency_key: Optional[str] = None) -> str:
    task = {"ingest_file": jobs.ingest_file, "extract_nameplate": jobs.extract_nameplate,
            "refresh_lifecycle": jobs.refresh_lifecycle}[kind]
    store = get_store()
    job_id = uuid7()
    if idempotency_key:
        owner = store.claim_idempotency(tenant_id, idempotency_key, job_id)
        if owner != job_id:
            return owner
    now = _now()
    store.put(JobStatus(job_id=job_id, state="queued", request_id=request_id, created_at=now,
                        updated_at=now, kind=kind, tenant_id=tenant_id))
    task.apply_async(kwargs={**params, "request_id": request_id, "tenant_id": tenant_id, "job_id": job_id})
    return job_id


def get_status(job_id: str, tenant_id: str) -> Optional[JobStatus]:
    s = get_store().get(job_id)
    return s if s and s.tenant_id == tenant_id else None
