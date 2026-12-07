"""E2E: machine from a PLC file -> walkdown on a phone -> observations (with an offline retry) ->
finish -> the device still shows its PLC data, and "Seen in walkdown" shows what differs.

Uses the in-memory store stand-ins (v3_harness + walkdown_fake) so it runs without Postgres;
the real store and RLS are covered by packages/store/tests/test_walkdowns_db.py.
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

NOW = "2026-12-07T09:30:00Z"


@pytest.fixture
def flow(monkeypatch, tmp_path):
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import jobs, machine_ingest, machines, plants, walkdowns
    from v3_harness import install_fake_store, make_client
    from walkdown_fake import install_fake_walkdowns

    from documents_fake import install_fake_documents

    db = install_fake_store(monkeypatch)
    install_fake_walkdowns(monkeypatch, db)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                            walkdowns.router)
    yield client
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def obs(kind, **kw):
    return {"id": str(uuid.uuid4()), "kind": kind, "observed_at": NOW, **kw}


def test_walkdown_end_to_end(flow):
    c = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Press 1"}).json()["id"]
    data = (FIXTURES / "sample_controller.L5X").read_bytes()
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("sample_controller.L5X", data)})
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    devices = c.get(f"/machines/{mid}/devices").json()["items"]
    assert len(devices) >= 2
    first, second = devices[0], devices[1]
    plc_catalog = first["device"]["raw_catalog_number"]

    # Start offline: the phone made the walkdown id, so starting twice is one walkdown.
    wid = str(uuid.uuid4())
    assert c.post(f"/machines/{mid}/walkdowns", json={"id": wid}).status_code == 201
    assert c.post(f"/machines/{mid}/walkdowns", json={"id": wid}).json()["id"] == wid

    queued = [
        obs("wrong_part", device_id=first["id"], seen_catalog_number="1756-OB16/C"),
        obs("spares", device_id=first["id"], spares_on_shelf=2),
        obs("confirm", device_id=second["id"]),
        obs("add_device", seen_catalog_number="25B-D010N104", device_name="Hydraulic drive",
            cabinet="Unassigned"),
        obs("nameplate", device_id=second["id"], seen_catalog_number=second["device"]["raw_catalog_number"],
            origin="nameplate_ai", confidence=0.74),
    ]
    r1 = c.post(f"/walkdowns/{wid}/observations", json={"observations": queued[:3]})
    assert len(r1.json()["accepted"]) == 3
    # The connection dropped before the phone saw the answer: it resends the whole queue.
    r2 = c.post(f"/walkdowns/{wid}/observations", json={"observations": queued})
    assert len(r2.json()["accepted"]) == 2 and len(r2.json()["duplicates"]) == 3
    assert len(c.get(f"/walkdowns/{wid}/observations").json()["items"]) == 5

    done = c.post(f"/walkdowns/{wid}/finish").json()
    assert done["status"] == "finished" and done["observation_count"] == 5

    # PLC data is untouched; the walkdown view sits next to it.
    after = {d["id"]: d for d in c.get(f"/machines/{mid}/devices").json()["items"]}
    assert after[first["id"]]["device"]["raw_catalog_number"] == plc_catalog
    seen = c.get(f"/devices/{first['id']}/observations").json()["items"]
    wrong = next(x for x in seen if x["kind"] == "wrong_part")
    assert wrong["seen_catalog_base"] == "1756-OB16" and wrong["seen_catalog_base"] != first["device"]["catalog_number"]
    assert wrong["walkdown_id"] == wid and wrong["observed_by"]
    ai = c.get(f"/devices/{second['id']}/observations").json()["items"]
    assert any(x["origin"] == "nameplate_ai" for x in ai)
