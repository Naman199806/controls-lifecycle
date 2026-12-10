"""JOBS_MODE=inline: run jobs inside the API process, for single-instance staging with no Redis.

Default (``JOBS_MODE`` unset or ``celery``) changes nothing: jobs go to Celery through Redis.
With ``JOBS_MODE=inline`` the API installs a jobqueue dispatcher (``set_dispatcher``) that hands
each job to a bounded thread pool. Job status lives in the normal jobqueue store (memory without
``REDIS_URL``), so ``GET /jobs/{id}`` works unchanged.

The API never imports worker code. The job runner is named by config, ``JOBS_INLINE_RUNNER``
(default ``worker.local:run_inline``), and resolved at startup; the staging image installs the
worker package next to the API (infra/render/Dockerfile). Missing or wrong config fails fast.

Limits: ``JOBS_INLINE_WORKERS`` threads (default 2) and ``JOBS_INLINE_MAX_PENDING`` jobs running
or waiting (default 16). A job over the bound fails at once with ``JOBS_INLINE_BUSY`` instead of
queueing without limit.

Restarts (brief 151): free hosts sleep and restart, and the jobs in flight die with the process. With
``DATABASE_URL`` set and no ``REDIS_URL``, job status lives in Postgres (``jobqueue.PostgresJobStore``,
migration 0067) with each job's arguments. At start-up, jobs left ``queued`` or ``running`` are
re-queued once when their kind is idempotent by file hash (``REQUEUE_SAFE_KINDS``); every other one is
marked ``interrupted`` (``JOB_INTERRUPTED``) so the uploader sees "upload again" instead of a spinner.
Exactly one instance: the start-up sweep assumes no other process is running these jobs.
"""
from __future__ import annotations

import contextvars
import importlib
import logging
import os
import threading
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from fastapi import FastAPI
from jobqueue import JobStatus, PostgresJobStore, get_store, set_dispatcher, set_store

from .settings import SettingsError

MODES = ("celery", "inline")
DEFAULT_RUNNER = "worker.local:run_inline"
BUSY_CODE = "JOBS_INLINE_BUSY"
INTERNAL_CODE = "JOB_INTERNAL_ERROR"
# Kinds safe to run twice: the document row is deduplicated by (tenant, sha256), devices are upserted
# (store.devices.upsert_from_ingest) and work orders upsert on (tenant, source_format, external_id).
# Anything that creates new rows per run (asset imports, AI extractions, digests) is not on this list.
REQUEUE_SAFE_KINDS = ("ingest_file", "ingest_into_machine", "import_work_orders")

Runner = Callable[[str, dict[str, Any]], None]
log = logging.getLogger("api.inline_jobs")


def jobs_mode(env: Mapping[str, str]) -> str:
    """``celery`` (default) or ``inline``; anything else is a startup error."""
    mode = (env.get("JOBS_MODE") or "").strip().lower() or "celery"
    if mode not in MODES:
        raise SettingsError(f"Invalid configuration: JOBS_MODE must be one of {', '.join(MODES)}")
    return mode


def load_runner(spec: str) -> Runner:
    """Resolve ``module:attr`` to a callable(kind, kwargs)."""
    module_name, sep, attr = spec.partition(":")
    if not sep or not module_name or not attr:
        raise SettingsError("Invalid configuration: JOBS_INLINE_RUNNER must look like 'module:function'")
    try:
        fn = getattr(importlib.import_module(module_name), attr)
    except (ImportError, AttributeError) as exc:
        raise SettingsError(
            f"Invalid configuration: JOBS_INLINE_RUNNER {spec!r} cannot be loaded "
            f"({type(exc).__name__}); is the worker package installed in this image?") from None
    if not callable(fn):
        raise SettingsError(f"Invalid configuration: JOBS_INLINE_RUNNER {spec!r} is not callable")
    return fn


def _fail(job_id: Optional[str], code: str, message: str, *, only_if_unfinished: bool) -> None:
    if not job_id:
        return
    store = get_store()
    cur: Optional[JobStatus] = store.get(job_id)
    if cur is None or (only_if_unfinished and cur.state in ("succeeded", "failed")):
        return
    store.put(JobStatus.model_validate({
        **cur.model_dump(), "state": "failed", "error": {"code": code, "message": message},
        "updated_at": datetime.now(timezone.utc)}))


def _save_params(job_id: Optional[str], kwargs: dict[str, Any]) -> None:
    """Keep the job's arguments next to its status so a restart can send it again (Postgres store only)."""
    save = getattr(get_store(), "save_params", None)
    if not job_id or save is None:
        return
    try:
        save(job_id, kwargs)
    except Exception as exc:  # status keeps working; only the automatic re-queue is lost for this job
        log.warning("job params not saved", extra={"code": "JOB_PARAMS_NOT_SAVED", "error_type": type(exc).__name__})


class InlineJobPool:
    """Bounded in-process job runner. ``dispatch`` matches jobqueue's Dispatcher signature."""

    def __init__(self, runner: Runner, *, max_workers: int = 2, max_pending: int = 16):
        if max_workers < 1 or max_pending < max_workers:
            raise SettingsError("Invalid configuration: need JOBS_INLINE_WORKERS >= 1 and "
                                "JOBS_INLINE_MAX_PENDING >= JOBS_INLINE_WORKERS")
        self.max_workers, self.max_pending = max_workers, max_pending
        self._runner = runner
        self._slots = threading.BoundedSemaphore(max_pending)
        self._lock = threading.Lock()
        self._pending = 0
        self._closed = False
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="inline-job")

    @property
    def pending(self) -> int:
        return self._pending

    @property
    def alive(self) -> bool:
        return not self._closed

    def dispatch(self, kind: str, kwargs: dict[str, Any]) -> None:
        job_id = kwargs.get("job_id")
        if self._closed or not self._slots.acquire(blocking=False):
            log.warning("inline job rejected: pool full", extra={"code": BUSY_CODE})
            _fail(job_id, BUSY_CODE, "server is busy, try again shortly", only_if_unfinished=False)
            return
        with self._lock:
            self._pending += 1
        _save_params(job_id, kwargs)
        ctx = contextvars.copy_context()  # keeps request_id / tenant_id on the job's log lines
        try:
            self._executor.submit(ctx.run, self._run, kind, kwargs)
        except RuntimeError:  # executor shut down between the check and submit
            self._release()
            _fail(job_id, BUSY_CODE, "server is shutting down, try again shortly", only_if_unfinished=False)

    def _run(self, kind: str, kwargs: dict[str, Any]) -> None:
        try:
            self._runner(kind, kwargs)
        except Exception as exc:  # the worker normally records failures itself; this is the backstop
            log.error("inline job crashed", extra={"code": INTERNAL_CODE, "error_type": type(exc).__name__})
            _fail(kwargs.get("job_id"), INTERNAL_CODE, f"unexpected error: {type(exc).__name__}",
                  only_if_unfinished=True)
        finally:
            self._release()

    def _release(self) -> None:
        with self._lock:
            self._pending -= 1
        self._slots.release()

    def shutdown(self) -> None:
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise SettingsError(f"Invalid configuration: {name} must be an integer") from None


def recover_jobs(pool: InlineJobPool, store: Any = None) -> dict[str, int]:
    """Start-up sweep: re-dispatch jobs the last process left unfinished, or mark them interrupted.

    A no-op for stores without ``recover_unfinished`` (memory: nothing survived to recover)."""
    store = get_store() if store is None else store
    recover = getattr(store, "recover_unfinished", None)
    if recover is None:
        return {"requeued": 0, "interrupted": 0}
    rec = recover(REQUEUE_SAFE_KINDS, max_attempts=1)
    for job in rec.requeued:
        pool.dispatch(job.kind, {**job.params, "job_id": job.job_id})
    pruned = store.prune() if hasattr(store, "prune") else 0
    if rec.requeued or rec.interrupted:
        log.warning("inline jobs recovered after restart", extra={
            "code": "JOBS_RECOVERED", "requeued": len(rec.requeued), "interrupted": len(rec.interrupted)})
    return {"requeued": len(rec.requeued), "interrupted": len(rec.interrupted), "pruned": pruned}


def _status_store(env: Mapping[str, str], engine_for: Optional[Callable[[str], Any]]):
    """Postgres job status when DATABASE_URL is set and REDIS_URL is not; otherwise keep the default."""
    url = (env.get("DATABASE_URL") or "").strip()
    if not url or (env.get("REDIS_URL") or "").strip():
        return None
    if engine_for is None:
        from ..db import _engine_for as engine_for
    return PostgresJobStore(engine_for(url))


def install_inline_jobs(app: FastAPI, env: Optional[Mapping[str, str]] = None, *,
                        engine_for: Optional[Callable[[str], Any]] = None) -> Optional[InlineJobPool]:
    """In inline mode: build the pool, install it as the dispatcher, keep job status in Postgres when
    there is a database, add a /ready check, a start-up recovery sweep and a shutdown hook.
    In celery mode: do nothing and return None."""
    env = os.environ if env is None else env
    if jobs_mode(env) != "inline":
        return None
    runner = load_runner((env.get("JOBS_INLINE_RUNNER") or "").strip() or DEFAULT_RUNNER)
    pool = InlineJobPool(runner, max_workers=_int(env, "JOBS_INLINE_WORKERS", 2),
                         max_pending=_int(env, "JOBS_INLINE_MAX_PENDING", 16))
    store = _status_store(env, engine_for)
    if store is not None:
        set_store(store)
    set_dispatcher(pool.dispatch)
    app.state.inline_jobs = pool
    app.state.readiness.register("jobs", lambda: pool.alive)

    def _recover() -> None:
        try:
            recover_jobs(pool)
        except Exception as exc:  # a database hiccup at boot must not keep the API down
            log.error("inline job recovery failed", extra={"code": "JOBS_RECOVERY_FAILED",
                                                           "error_type": type(exc).__name__})

    app.router.on_startup.append(_recover)
    app.router.on_shutdown.append(pool.shutdown)
    log.info("jobs run inline", extra={"workers": pool.max_workers, "max_pending": pool.max_pending,
                                       "status_store": "postgres" if store is not None else "default"})
    return pool
