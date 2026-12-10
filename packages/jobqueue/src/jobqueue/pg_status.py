"""Job status in Postgres (migration 0067), for the single-process inline API on free hosts.

Memory status dies with the process; on a host that sleeps or restarts, an upload then silently disappears.
This store keeps the same JobStore contract in Postgres, plus what a restart needs:

* ``save_params`` keeps the job's arguments (ids and file references, never file contents) so it can be re-sent.
* ``recover_unfinished`` runs once at start-up. Jobs left ``queued`` or ``running`` are lost from the old
  process. A kind in ``requeue_kinds`` (idempotent by file hash) whose ``attempts`` are under the limit goes back
  to ``queued`` and is returned for re-dispatch; every other one becomes ``interrupted`` with ``JOB_INTERRUPTED``.
* ``prune`` drops finished rows older than the status TTL (7 days), like the Redis store's expiry.

The caller passes the engine; this library never reads env vars. Every statement runs as ``service_role``
(writes are not allowed to plant users), set per transaction like ``store.service_session``.
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from jobqueue.status import IDEMPOTENCY_TTL_S, STATUS_TTL_S, JobStatus

INTERRUPTED_CODE = "JOB_INTERRUPTED"
INTERRUPTED_MESSAGE = "The server restarted while this job was running. Upload the file again."
UNFINISHED = ("queued", "running")


@dataclass(frozen=True)
class Requeued:
    job_id: str
    kind: str
    params: dict[str, Any]


@dataclass(frozen=True)
class Recovery:
    requeued: list[Requeued]
    interrupted: list[str]


def _uuid(job_id: str) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(job_id))
    except ValueError:
        return None


def _json(value: Any) -> Optional[str]:
    return None if value is None else json.dumps(value, default=str, sort_keys=True)


def _load(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


class PostgresJobStore:
    def __init__(self, engine, *, role: Optional[str] = "service_role"):
        self._engine = engine
        self._role = role

    @contextmanager
    def _tx(self) -> Iterator[Any]:
        from sqlalchemy import text

        with self._engine.begin() as conn:
            if self._role:
                conn.execute(text(f'set local role "{self._role}"'))
            yield conn

    @staticmethod
    def _sql(q: str):
        from sqlalchemy import text

        return text(q)

    # --- JobStore contract -------------------------------------------------------------------------------

    def get(self, job_id: str) -> Optional[JobStatus]:
        jid = _uuid(job_id)
        if jid is None:
            return None
        with self._tx() as c:
            r = c.execute(self._sql(
                "select job_id, tenant, kind, state, request_id, result, error, created_at, updated_at "
                "from job_status where job_id = :id"), {"id": jid}).mappings().first()
        if r is None:
            return None
        return JobStatus(job_id=str(r["job_id"]), state=r["state"], result=_load(r["result"]),
                         error=_load(r["error"]), request_id=r["request_id"], created_at=r["created_at"],
                         updated_at=r["updated_at"], kind=r["kind"], tenant_id=r["tenant"])

    def put(self, status: JobStatus) -> None:
        d = status.model_dump(mode="json")
        with self._tx() as c:
            c.execute(self._sql(
                "insert into job_status (job_id, tenant, kind, state, request_id, result, error, created_at, updated_at) "
                "values (:id, :t, :k, :s, :r, cast(:res as jsonb), cast(:err as jsonb), :ca, :ua) "
                "on conflict (job_id) do update set state = excluded.state, result = excluded.result, "
                "error = excluded.error, updated_at = excluded.updated_at, request_id = excluded.request_id"),
                {"id": uuid.UUID(status.job_id), "t": status.tenant_id, "k": status.kind, "s": status.state,
                 "r": status.request_id, "res": _json(d["result"]), "err": _json(d["error"]),
                 "ca": status.created_at, "ua": status.updated_at})

    def claim_idempotency(self, tenant_id: str, key: str, job_id: str) -> str:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=IDEMPOTENCY_TTL_S)
        with self._tx() as c:
            owner = c.execute(self._sql(
                "insert into job_idempotency (tenant, key, job_id) values (:t, :k, :j) "
                "on conflict (tenant, key) do update set job_id = excluded.job_id, claimed_at = now() "
                "where job_idempotency.claimed_at < :cutoff returning job_id"),
                {"t": tenant_id, "k": key, "j": uuid.UUID(job_id), "cutoff": cutoff}).scalar()
            if owner is None:
                owner = c.execute(self._sql(
                    "select job_id from job_idempotency where tenant = :t and key = :k"),
                    {"t": tenant_id, "k": key}).scalar()
        return str(owner) if owner is not None else job_id

    # --- restart support ---------------------------------------------------------------------------------

    def save_params(self, job_id: str, params: dict[str, Any]) -> None:
        """Keep the job's arguments so a restart can send it again. No-op for an unknown job."""
        jid = _uuid(job_id)
        if jid is None:
            return
        with self._tx() as c:
            c.execute(self._sql("update job_status set params = cast(:p as jsonb) where job_id = :id"),
                      {"p": _json(params), "id": jid})

    def recover_unfinished(self, requeue_kinds: Iterable[str], *, max_attempts: int = 1) -> Recovery:
        """Start-up sweep (one instance only). Requeue safe jobs once; mark the rest interrupted."""
        kinds = sorted(set(requeue_kinds))
        now = datetime.now(timezone.utc)
        error = _json({"code": INTERRUPTED_CODE, "message": INTERRUPTED_MESSAGE})
        with self._tx() as c:
            again = c.execute(self._sql(
                "update job_status set state = 'queued', attempts = attempts + 1, error = null, updated_at = :now "
                "where state in ('queued', 'running') and kind = any(:kinds) and attempts < :max "
                "and params is not null returning job_id, kind, params"),
                {"now": now, "kinds": kinds, "max": max_attempts}).mappings().all()
            lost = c.execute(self._sql(
                "update job_status set state = 'interrupted', error = cast(:err as jsonb), updated_at = :now "
                "where state in ('queued', 'running') and not (job_id = any(:again)) returning job_id"),
                {"err": error, "now": now, "again": [r["job_id"] for r in again]}).scalars().all()
        return Recovery(
            requeued=[Requeued(str(r["job_id"]), r["kind"], _load(r["params"])) for r in again],
            interrupted=sorted(str(j) for j in lost))

    def prune(self, *, older_than_s: int = STATUS_TTL_S) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=older_than_s)
        with self._tx() as c:
            n = c.execute(self._sql(
                "delete from job_status where updated_at < :cutoff and state not in ('queued', 'running')"),
                {"cutoff": cutoff}).rowcount
            c.execute(self._sql("delete from job_idempotency where claimed_at < :cutoff"),
                      {"cutoff": datetime.now(timezone.utc) - timedelta(seconds=IDEMPOTENCY_TTL_S)})
        return n or 0
