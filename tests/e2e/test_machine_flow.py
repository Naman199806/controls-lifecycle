"""E2E: plant -> line -> machine -> upload L5X -> job succeeds -> machine lists parsed devices.

Uses the in-memory store stand-in from services/api/tests/v3_harness.py so it runs
without Postgres; the real store is covered by the DB-backed API tests.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture
def flow(monkeypatch, tmp_path):
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import jobs, machine_ingest, machines, plants
    from v3_harness import install_fake_store, make_client

    from documents_fake import install_fake_documents

    install_fake_store(monkeypatch)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router)
    yield client
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_ingest_into_machine_end_to_end(flow):
    c = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Press 1"}).json()["id"]

    data = (FIXTURES / "sample_controller.L5X").read_bytes()
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("sample_controller.L5X", data)})
    assert r.status_code == 202, r.text
    job = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "succeeded", job
    assert job["result"]["devices_upserted"] > 0

    devices = c.get(f"/machines/{mid}/devices").json()["items"]
    assert len(devices) == job["result"]["devices_upserted"]
    assert all(d["machine_id"] == mid for d in devices)
