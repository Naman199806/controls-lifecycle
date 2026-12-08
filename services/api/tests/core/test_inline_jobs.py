"""JOBS_MODE=inline: jobs run in a bounded in-process thread pool (staging without Redis/worker)."""
from __future__ import annotations

import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import core
from api.core import SettingsError
from api.core.inline_jobs import (
    BUSY_CODE, INTERNAL_CODE, InlineJobPool, install_inline_jobs, jobs_mode, load_runner,
)
from api.core.request_id import request_id_var
from api.core.settings import Settings
from jobqueue import MemoryJobStore, set_dispatcher, set_store, submit
from jobqueue import client as jq_client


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


def _state(job_id):
    from jobqueue import get_store
    return get_store().get(job_id)


# --- mode selection ---------------------------------------------------------------------

def test_default_mode_is_celery():
    assert jobs_mode({}) == "celery"
    assert jobs_mode({"JOBS_MODE": " "}) == "celery"


def test_inline_mode_is_case_insensitive():
    assert jobs_mode({"JOBS_MODE": "Inline"}) == "inline"


def test_unknown_mode_fails_fast():
    with pytest.raises(SettingsError, match="JOBS_MODE"):
        jobs_mode({"JOBS_MODE": "lambda"})


def test_celery_mode_leaves_dispatcher_alone():
    sentinel = lambda kind, kwargs: None  # noqa: E731
    set_dispatcher(sentinel)
    app = FastAPI()
    core.install(app, Settings(_env_file=None, APP_ENV="test"))
    assert install_inline_jobs(app, env={}) is None
    assert jq_client._dispatcher is sentinel
    assert "jobs" not in app.state.readiness._checks


# --- runner loading ---------------------------------------------------------------------

def test_load_runner_resolves_module_colon_attr():
    fn = load_runner("api.core.inline_jobs:jobs_mode")
    assert fn is jobs_mode


@pytest.mark.parametrize("spec", ["nocolon", "no_such_module_xyz:run", "api.core.inline_jobs:nope"])
def test_bad_runner_fails_fast(spec):
    with pytest.raises(SettingsError, match="JOBS_INLINE_RUNNER"):
        load_runner(spec)


# --- the pool ---------------------------------------------------------------------------

def test_pool_runs_job_off_the_request_thread_with_context():
    seen = {}
    done = threading.Event()

    def runner(kind, kwargs):
        seen.update(kind=kind, kwargs=kwargs, thread=threading.current_thread().name,
                    rid=request_id_var.get())
        done.set()

    pool = InlineJobPool(runner, max_workers=1, max_pending=4)
    set_dispatcher(pool.dispatch)
    token = request_id_var.set("rid-inline-1")
    try:
        job_id = submit("ingest_file", {"document_ref": "x"}, request_id="rid-inline-1", tenant_id="t1")
    finally:
        request_id_var.reset(token)
    assert done.wait(5)
    assert seen["kind"] == "ingest_file" and seen["kwargs"]["job_id"] == job_id
    assert seen["thread"] != threading.current_thread().name
    assert seen["rid"] == "rid-inline-1"
    pool.shutdown()


def test_pool_is_bounded_and_fails_overflow_jobs_cleanly():
    release = threading.Event()
    started = threading.Event()

    def runner(kind, kwargs):
        started.set()
        release.wait(5)

    pool = InlineJobPool(runner, max_workers=1, max_pending=2)
    set_dispatcher(pool.dispatch)
    a = submit("ingest_file", {}, request_id="r", tenant_id="t1")
    assert started.wait(5)
    b = submit("ingest_file", {}, request_id="r", tenant_id="t1")
    c = submit("ingest_file", {}, request_id="r", tenant_id="t1")  # over the bound
    s = _state(c)
    assert s.state == "failed" and s.error.code == BUSY_CODE
    assert _state(a).state != "failed" and _state(b).state != "failed"
    release.set()
    assert _wait(lambda: pool.pending == 0)
    # capacity frees up again
    d = submit("ingest_file", {}, request_id="r", tenant_id="t1")
    assert _state(d).state != "failed"
    pool.shutdown()


def test_runner_crash_marks_job_failed():
    def runner(kind, kwargs):
        raise RuntimeError("boom with customer text that must not leak")

    pool = InlineJobPool(runner, max_workers=1, max_pending=2)
    set_dispatcher(pool.dispatch)
    job_id = submit("ingest_file", {}, request_id="r", tenant_id="t1")
    assert _wait(lambda: _state(job_id).state == "failed")
    err = _state(job_id).error
    assert err.code == INTERNAL_CODE and "customer" not in err.message
    pool.shutdown()


def test_runner_that_finishes_the_job_itself_is_not_overwritten():
    from jobqueue import get_store

    def runner(kind, kwargs):
        s = get_store().get(kwargs["job_id"])
        get_store().put(s.model_copy(update={"state": "succeeded", "result": {"ok": True}}))

    pool = InlineJobPool(runner, max_workers=1, max_pending=2)
    set_dispatcher(pool.dispatch)
    job_id = submit("ingest_file", {}, request_id="r", tenant_id="t1")
    assert _wait(lambda: pool.pending == 0)
    assert _state(job_id).state == "succeeded"
    pool.shutdown()


def test_pool_rejects_bad_bounds():
    with pytest.raises(SettingsError):
        InlineJobPool(lambda k, kw: None, max_workers=0, max_pending=1)
    with pytest.raises(SettingsError):
        InlineJobPool(lambda k, kw: None, max_workers=2, max_pending=1)


# --- wiring into an app -----------------------------------------------------------------

def _app():
    app = FastAPI()
    core.install(app, Settings(_env_file=None, APP_ENV="test"))
    return app


def test_install_inline_sets_dispatcher_and_readiness():
    ran = threading.Event()
    env = {"JOBS_MODE": "inline", "JOBS_INLINE_RUNNER": "tests_inline_runner:run",
           "JOBS_INLINE_WORKERS": "1", "JOBS_INLINE_MAX_PENDING": "3"}
    import sys
    import types
    mod = types.ModuleType("tests_inline_runner")
    mod.run = lambda kind, kwargs: ran.set()
    sys.modules["tests_inline_runner"] = mod
    try:
        app = _app()
        pool = install_inline_jobs(app, env=env)
        assert pool is not None and pool.max_workers == 1 and pool.max_pending == 3
        assert jq_client._dispatcher == pool.dispatch
        submit("scan_alerts", {}, request_id="r", tenant_id="t1")
        assert ran.wait(5)
        with TestClient(app) as c:
            r = c.get("/ready")
            assert r.status_code == 200 and "jobs" in r.json()["checks"]
        # lifespan shutdown stopped the pool: readiness now fails
        assert pool.alive is False
        with TestClient(app) as c:
            assert c.get("/ready").json()["failing"] == ["jobs"]
    finally:
        sys.modules.pop("tests_inline_runner", None)


def test_install_inline_rejects_non_numeric_bounds():
    with pytest.raises(SettingsError, match="JOBS_INLINE_WORKERS"):
        install_inline_jobs(_app(), env={"JOBS_MODE": "inline", "JOBS_INLINE_WORKERS": "two",
                                         "JOBS_INLINE_RUNNER": "api.core.inline_jobs:jobs_mode"})
