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
queueing without limit. Jobs in flight are lost if the process stops (free hosts sleep and
restart): fine for staging, which is why production keeps Celery.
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
from jobqueue import JobStatus, get_store, set_dispatcher

from .settings import SettingsError

MODES = ("celery", "inline")
DEFAULT_RUNNER = "worker.local:run_inline"
BUSY_CODE = "JOBS_INLINE_BUSY"
INTERNAL_CODE = "JOB_INTERNAL_ERROR"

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


def install_inline_jobs(app: FastAPI, env: Optional[Mapping[str, str]] = None) -> Optional[InlineJobPool]:
    """In inline mode: build the pool, install it as the dispatcher, add a /ready check and a
    shutdown hook. In celery mode: do nothing and return None."""
    env = os.environ if env is None else env
    if jobs_mode(env) != "inline":
        return None
    runner = load_runner((env.get("JOBS_INLINE_RUNNER") or "").strip() or DEFAULT_RUNNER)
    pool = InlineJobPool(runner, max_workers=_int(env, "JOBS_INLINE_WORKERS", 2),
                         max_pending=_int(env, "JOBS_INLINE_MAX_PENDING", 16))
    set_dispatcher(pool.dispatch)
    app.state.inline_jobs = pool
    app.state.readiness.register("jobs", lambda: pool.alive)
    app.router.on_shutdown.append(pool.shutdown)
    log.info("jobs run inline", extra={"workers": pool.max_workers, "max_pending": pool.max_pending})
    return pool
