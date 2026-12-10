"""JobStatus model and the store that holds it (memory for tests/dev, Redis for real)."""
from __future__ import annotations

import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional, Protocol

from pydantic import BaseModel

IDEMPOTENCY_TTL_S = 24 * 3600
STATUS_TTL_S = 7 * 24 * 3600


def uuid7() -> str:
    """UUIDv7 (sortable). Python 3.12 has no uuid.uuid7."""
    ms = int(time.time() * 1000)
    b = bytearray(ms.to_bytes(6, "big") + os.urandom(10))
    b[6] = (b[6] & 0x0F) | 0x70
    b[8] = (b[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(b)))


def _now() -> datetime:
    return datetime.now(timezone.utc)


class JobError(BaseModel):
    code: str
    message: str


class JobStatus(BaseModel):
    job_id: str
    state: Literal["queued", "running", "succeeded", "failed", "interrupted"]
    result: Optional[dict[str, Any]] = None
    error: Optional[JobError] = None
    request_id: str
    created_at: datetime
    updated_at: datetime
    kind: str = ""
    tenant_id: str = ""


class JobStore(Protocol):
    def get(self, job_id: str) -> Optional[JobStatus]: ...
    def put(self, status: JobStatus) -> None: ...
    def claim_idempotency(self, tenant_id: str, key: str, job_id: str) -> str:
        """Atomically bind key->job_id for 24h; return the job_id that owns the key."""


class MemoryJobStore:
    def __init__(self, clock=time.time):
        self._jobs: dict[str, JobStatus] = {}
        self._keys: dict[tuple[str, str], tuple[str, float]] = {}
        self._clock = clock

    def get(self, job_id):
        return self._jobs.get(job_id)

    def put(self, status):
        self._jobs[status.job_id] = status

    def claim_idempotency(self, tenant_id, key, job_id):
        k = (tenant_id, key)
        hit = self._keys.get(k)
        if hit and self._clock() - hit[1] < IDEMPOTENCY_TTL_S:
            return hit[0]
        self._keys[k] = (job_id, self._clock())
        return job_id


class RedisJobStore:
    def __init__(self, url: str):
        import redis
        self._r = redis.Redis.from_url(url, decode_responses=True)

    def get(self, job_id):
        raw = self._r.get(f"job:{job_id}")
        return JobStatus.model_validate_json(raw) if raw else None

    def put(self, status):
        self._r.set(f"job:{status.job_id}", status.model_dump_json(), ex=STATUS_TTL_S)

    def claim_idempotency(self, tenant_id, key, job_id):
        k = f"idem:{tenant_id}:{key}"
        if self._r.set(k, job_id, nx=True, ex=IDEMPOTENCY_TTL_S):
            return job_id
        return self._r.get(k) or job_id


_store: Optional[JobStore] = None


def get_store() -> JobStore:
    global _store
    if _store is None:
        url = os.environ.get("REDIS_URL")
        _store = RedisJobStore(url) if url and os.environ.get("JOB_STORE", "redis") == "redis" else MemoryJobStore()
    return _store


def set_store(store: Optional[JobStore]) -> None:
    global _store
    _store = store


def transition(job_id: str, state: str, *, result=None, error: Optional[JobError] = None) -> JobStatus:
    store = get_store()
    cur = store.get(job_id)
    if cur is None:
        raise KeyError(job_id)
    new = cur.model_copy(update={"state": state, "result": result, "error": error, "updated_at": _now()})
    store.put(new)
    return new
