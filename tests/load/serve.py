"""Run the API for a load test in one process, with the worker's tasks on an in-process thread pool.

    python -m tests.load.serve --database-url <url> [--port 8000] [--job-workers 4]

Why one process: without Redis (no Docker on the load box) the job status store is in memory, so the
API and the worker must share a process. Jobs run the real worker tasks (`worker.local.TASKS`) on
`--job-workers` threads, standing in for that many Celery worker processes. Against `make up`
(Redis + Celery) point k6 at the compose API instead and skip this script.

Settings for the run (printed at start): APP_ENV=test, AI_PROVIDER=fake, SUPABASE_JWT_SECRET=<load
secret>, RATE_LIMIT_PER_MIN=0 (the per-key limiter would otherwise turn the test into a 429 test).
"""
from __future__ import annotations

import argparse
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .localdb import OUT, sqlalchemy_url

DEFAULT_SECRET = "load-test-secret-not-for-prod"


def configure_env(database_url: str, jwt_secret: str = DEFAULT_SECRET) -> dict[str, str]:
    env = {
        "APP_ENV": "test",
        "AI_PROVIDER": "fake",
        "DATABASE_URL": sqlalchemy_url(database_url),
        "SUPABASE_JWT_SECRET": jwt_secret,
        "RATE_LIMIT_PER_MIN": "0",
        "DOCUMENT_ROOT": str(OUT / "documents"),
        "LOG_LEVEL": os.environ.get("LOG_LEVEL", "WARNING"),
    }
    os.environ.update(env)
    return env


def install_job_pool(workers: int) -> ThreadPoolExecutor:
    """Route submitted jobs to the real worker tasks on a thread pool (status in MemoryJobStore)."""
    from jobqueue import MemoryJobStore, set_dispatcher, set_store
    from worker.local import TASKS

    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="job")
    set_store(MemoryJobStore())
    set_dispatcher(lambda kind, kwargs: pool.submit(TASKS[kind].apply, kwargs=kwargs))
    return pool


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--job-workers", type=int, default=4)
    ap.add_argument("--jwt-secret", default=DEFAULT_SECRET)
    ap.add_argument("--workers", type=int, default=1,
                    help="API processes. >1 is for api.js only: jobs need the shared in-memory status store")
    a = ap.parse_args(argv)
    env = configure_env(a.database_url, a.jwt_secret)
    print({k: ("<set>" if k in ("DATABASE_URL", "SUPABASE_JWT_SECRET") else v) for k, v in env.items()})
    Path(env["DOCUMENT_ROOT"]).mkdir(parents=True, exist_ok=True)
    import uvicorn

    if a.workers > 1:  # children inherit os.environ; no job pool (ingest.js needs --workers 1)
        uvicorn.run("api.main:app", host="127.0.0.1", port=a.port, workers=a.workers,
                    log_level="warning", access_log=False)
        return
    install_job_pool(a.job_workers)
    from api.main import create_app

    uvicorn.run(create_app(), host="127.0.0.1", port=a.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
