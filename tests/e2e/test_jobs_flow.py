"""Upload L5X via /jobs/ingest, poll, read devices. Celery eager, memory store, no network."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.delenv("REDIS_URL", raising=False)
    from api.main import app
    from api.routes import jobs
    from worker import deps
    from worker.app import app as celery_app
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store

    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False
    set_store(MemoryJobStore())
    from jobqueue import set_dispatcher
    from worker.local import dispatch
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    if not any(getattr(r, "path", "") == "/jobs/ingest" for r in app.routes):
        app.include_router(jobs.router)
    yield TestClient(app)
    deps.configure()
    set_store(None)


def test_ingest_job_returns_devices(client):
    r = client.post("/jobs/ingest", files={"file": ("plant.L5X", L5X.read_bytes())},
                    headers={"Idempotency-Key": "e2e-1", "X-Request-ID": "rid-jobs-1"})
    assert r.status_code == 202
    s = client.get(f"/jobs/{r.json()['job_id']}").json()
    assert s["state"] == "succeeded" and s["request_id"] == "rid-jobs-1"
    assert len(s["result"]["devices"]) > 0
