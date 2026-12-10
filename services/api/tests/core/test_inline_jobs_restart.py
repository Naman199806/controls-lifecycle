"""Brief 151: inline jobs survive a restart. Status in Postgres, safe jobs re-queued once, the rest interrupted.

The Postgres cases skip without STORE_TEST_DATABASE_URL; each uses its own schema, dropped afterwards.
"""
from __future__ import annotations

import os
import uuid
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core.health import ReadinessChecks
from api.core.inline_jobs import REQUEUE_SAFE_KINDS, InlineJobPool, install_inline_jobs, recover_jobs
from jobqueue import (INTERRUPTED_CODE, JobStatus, MemoryJobStore, PostgresJobStore, Recovery, Requeued,
                      get_store, set_dispatcher, set_store, submit)
from jobqueue.status import transition, uuid7

MIGRATION = Path(__file__).resolve().parents[4] / "db" / "migrations" / "0067_job_status.sql"


@pytest.fixture(autouse=True)
def _isolated_jobqueue():
    set_store(MemoryJobStore())
    set_dispatcher(None)
    yield
    set_dispatcher(None)
    set_store(None)


def _wait(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


def _app() -> FastAPI:
    app = FastAPI()
    app.state.readiness = ReadinessChecks()
    return app


class RecordingStore(MemoryJobStore):
    """Memory store with the Postgres store's restart hooks, to test the API side without a database."""

    def __init__(self, recovery: Recovery):
        super().__init__()
        self.recovery = recovery
        self.params: dict[str, dict] = {}
        self.pruned = 0

    def save_params(self, job_id, params):
        self.params[job_id] = params

    def recover_unfinished(self, kinds, *, max_attempts=1):
        self.asked = (tuple(kinds), max_attempts)
        return self.recovery

    def prune(self):
        self.pruned += 1
        return 0


def test_only_hash_idempotent_imports_are_requeued():
    assert set(REQUEUE_SAFE_KINDS) == {"ingest_file", "ingest_into_machine", "import_work_orders"}
    for unsafe in ("extract_nameplate", "import_assets", "chat_answer", "send_alert_digest"):
        assert unsafe not in REQUEUE_SAFE_KINDS


def test_dispatch_saves_job_params_for_a_later_restart():
    store = RecordingStore(Recovery([], []))
    set_store(store)
    pool = InlineJobPool(lambda kind, kw: None, max_workers=1, max_pending=2)
    set_dispatcher(pool.dispatch)
    jid = submit("ingest_file", {"document_ref": "d1", "filename": "a.L5X"}, request_id="r", tenant_id="t")
    assert store.params[jid]["document_ref"] == "d1"
    assert store.params[jid]["job_id"] == jid
    pool.shutdown()


def test_recover_redispatches_requeued_jobs_with_their_own_id():
    store = RecordingStore(Recovery(
        requeued=[Requeued("j-1", "ingest_file", {"document_ref": "d1", "filename": "a.L5X", "tenant_id": "t"})],
        interrupted=["j-2"]))
    ran: list[tuple[str, dict]] = []
    pool = InlineJobPool(lambda kind, kw: ran.append((kind, kw)), max_workers=1, max_pending=2)
    out = recover_jobs(pool, store)
    assert out["requeued"] == 1 and out["interrupted"] == 1
    assert store.asked == (REQUEUE_SAFE_KINDS, 1)
    assert store.pruned == 1
    assert _wait(lambda: ran)
    assert ran == [("ingest_file", {"document_ref": "d1", "filename": "a.L5X", "tenant_id": "t", "job_id": "j-1"})]
    pool.shutdown()


def test_recover_is_a_no_op_for_the_memory_store():
    pool = InlineJobPool(lambda kind, kw: None, max_workers=1, max_pending=2)
    assert recover_jobs(pool, MemoryJobStore()) == {"requeued": 0, "interrupted": 0}
    pool.shutdown()


def test_database_url_without_redis_selects_postgres_status():
    seen = []
    app = _app()
    install_inline_jobs(app, {"JOBS_MODE": "inline", "JOBS_INLINE_RUNNER": "builtins:print",
                              "DATABASE_URL": "postgresql://example/db"},
                        engine_for=lambda url: seen.append(url) or object())
    assert isinstance(get_store(), PostgresJobStore)
    assert seen == ["postgresql://example/db"]
    app.state.inline_jobs.shutdown()


@pytest.mark.parametrize("env", [{}, {"DATABASE_URL": "postgresql://x/db", "REDIS_URL": "redis://r:6379/0"}])
def test_status_store_unchanged_without_database_or_with_redis(env):
    before = get_store()
    app = _app()
    install_inline_jobs(app, {"JOBS_MODE": "inline", "JOBS_INLINE_RUNNER": "builtins:print", **env},
                        engine_for=lambda url: pytest.fail("no engine expected"))
    assert get_store() is before
    app.state.inline_jobs.shutdown()


def test_startup_runs_recovery_and_survives_a_database_error():
    class Broken(MemoryJobStore):
        def recover_unfinished(self, kinds, *, max_attempts=1):
            raise ConnectionError("db down")

    set_store(Broken())
    app = _app()
    app.get("/ok")(lambda: {"ok": True})
    install_inline_jobs(app, {"JOBS_MODE": "inline", "JOBS_INLINE_RUNNER": "builtins:print"})
    with TestClient(app) as client:  # startup hook runs here and must not raise
        assert client.get("/ok").json() == {"ok": True}


# --- real Postgres: a process dies mid-job, the next one picks up ---------------------------------------

def _pg_url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL", "")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _schema_url(url: str, schema: str) -> str:
    return url + ("&" if "?" in url else "?") + f"options=-csearch_path%3D{schema},public"


def _base_shim(schema: str) -> str:
    """Roles and my_tenant_ids() as Supabase / 0001 have them (kept if present), plus a throwaway schema
    so these tests never leave job tables in a shared test database."""
    return f"""
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then create role service_role nologin bypassrls; end if;
end $$;
grant usage on schema public to authenticated, service_role;
do $f$ begin
  if not exists (select 1 from pg_proc where proname = 'my_tenant_ids') then
    create function public.my_tenant_ids() returns setof uuid language sql stable as $$ select null::uuid where false $$;
  end if;
end $f$;
create schema {schema};
grant usage on schema {schema} to authenticated, service_role;
"""


@pytest.fixture
def engine():
    if not os.environ.get("STORE_TEST_DATABASE_URL"):
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    import sqlalchemy

    schema = f"jobq_{uuid.uuid4().hex[:10]}"
    base = sqlalchemy.create_engine(_pg_url())
    with base.begin() as c:
        c.exec_driver_sql(_base_shim(schema))
    eng = sqlalchemy.create_engine(_schema_url(_pg_url(), schema))
    with eng.begin() as c:
        c.exec_driver_sql(MIGRATION.read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    with base.begin() as c:
        c.exec_driver_sql(f"drop schema {schema} cascade")
    base.dispose()


def _boot(engine, runner):
    """One API process: inline pool + Postgres status + the start-up sweep (as Render boots it)."""
    app = _app()
    pool = install_inline_jobs(app, {"JOBS_MODE": "inline", "JOBS_INLINE_RUNNER": "builtins:print",
                                     "DATABASE_URL": "postgresql://test"}, engine_for=lambda url: engine)
    pool._runner = runner  # the real worker is covered by tests/e2e; here we control timing
    return app, pool


def test_restart_with_a_running_job_requeues_it_and_it_finishes(engine):
    started, release = threading.Event(), threading.Event()

    def stuck(kind, kw):  # process 1: the job starts, then the host goes to sleep
        transition(kw["job_id"], "running")
        started.set()
        release.wait(5)

    app1, pool1 = _boot(engine, stuck)
    ingest = submit("ingest_file", {"document_ref": "d1", "filename": "a.L5X"}, request_id="r1", tenant_id="t1")
    nameplate = submit("extract_nameplate", {"document_ref": "d2"}, request_id="r2", tenant_id="t1")
    assert started.wait(5)
    pool1.shutdown()  # the process is gone; nothing marks the jobs finished
    assert get_store().get(ingest).state == "running"

    done: list[str] = []

    def finish(kind, kw):  # process 2: the re-queued job runs to completion
        transition(kw["job_id"], "running")
        transition(kw["job_id"], "succeeded", result={"devices": [], "kind": kind})
        done.append(kw["job_id"])

    app2, pool2 = _boot(engine, finish)
    with TestClient(app2):
        assert _wait(lambda: done == [ingest])
    status = PostgresJobStore(engine).get(ingest)
    assert status.state == "succeeded" and status.result["kind"] == "ingest_file"
    lost = PostgresJobStore(engine).get(nameplate)
    assert lost.state == "interrupted" and lost.error.code == INTERRUPTED_CODE
    release.set()
    pool2.shutdown()


def test_a_requeued_job_that_dies_again_is_interrupted_not_looped(engine):
    store = PostgresJobStore(engine)
    now = datetime.now(timezone.utc)
    jid = uuid7()
    store.put(JobStatus(job_id=jid, state="running", request_id="r", created_at=now, updated_at=now,
                        kind="ingest_file", tenant_id="t1"))
    store.save_params(jid, {"document_ref": "d1", "filename": "a.L5X", "tenant_id": "t1", "request_id": "r"})

    runs: list[str] = []
    _, pool = _boot(engine, lambda kind, kw: (runs.append(kw["job_id"]), transition(kw["job_id"], "running")))
    assert recover_jobs(pool)["requeued"] == 1
    assert _wait(lambda: runs == [jid])
    pool.shutdown()
    assert _wait(lambda: store.get(jid).state == "running")

    _, pool = _boot(engine, lambda kind, kw: runs.append(kw["job_id"]))
    assert recover_jobs(pool) == {"requeued": 0, "interrupted": 1, "pruned": 0}
    assert store.get(jid).state == "interrupted"
    assert runs == [jid]
    pool.shutdown()
