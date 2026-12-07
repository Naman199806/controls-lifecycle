"""E2E (brief 57): plant -> machine -> L5X devices -> storeroom CSV -> CMMS work orders -> risk refresh
-> saved risk read back with its factors.

Read-only toward plant systems. Uses the in-memory store stand-ins (services/api/tests); the real store
is covered by packages/store/tests/test_risk_scores_db.py.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)
SRC = "https://vendor.example/lifecycle/sample"


@pytest.fixture
def flow(monkeypatch, tmp_path):
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import jobs, machine_ingest, machines, plants, risk, storerooms_v3, work_orders
    from documents_fake import install_fake_documents
    from risk_fake import install_fake_risk
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)
    fakes = install_fake_risk(monkeypatch, db)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                            storerooms_v3.router, work_orders.router, risk.router)
    client.app.dependency_overrides[risk.get_risk_clock] = lambda: (lambda: AS_OF)
    yield client, fakes
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_refresh_saves_failure_aware_risk_and_get_returns_it(flow):
    c, fakes = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Press 1", "criticality": 4}).json()["id"]
    r = c.post(f"/machines/{mid}/ingest",
               files={"file": ("sample_controller.L5X", (FIXTURES / "sample_controller.L5X").read_bytes())})
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    devices = c.get(f"/machines/{mid}/devices").json()["items"]
    target, other = devices[0], devices[1]

    # Nothing saved yet.
    assert c.get(f"/machines/{mid}/risk").json()["computed_at"] is None

    # A confirmed lifecycle record (catalog is shared, written by the review queue / bootstrap).
    t = target["device"]
    fakes.catalog.record(t["vendor"], t["catalog_number"], t["series"], "end_of_life", SRC)

    # Storeroom stock for the other device, in this plant.
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main crib"}).json()["id"]
    o = other["device"]
    csv = f"Part Number,Mfr,On Hand\n{o['raw_catalog_number']},Rockwell Automation,2\n".encode()
    assert c.put(f"/storerooms/{sid}/items", files={"file": ("crib.csv", csv, "text/csv")}).status_code == 200

    # CMMS failure history for the target device.
    wo = ("Ticket,Opened,Machine,Part,Kind,Minutes down\n"
          f"T-1,2026-06-01,Press 1,{t['raw_catalog_number']},repair,600\n"
          f"T-2,2026-09-01,Press 1,{t['raw_catalog_number']},repair,1000\n").encode()
    mapping = ('{"external_id":"Ticket","opened_at":"Opened","asset_ref":"Machine","part_ref":"Part",'
               '"type":"Kind","downtime_minutes":"Minutes down"}')
    imp = c.post("/work-orders/import", files={"file": ("cmms.csv", wo, "text/csv")},
                 data={"format": "generic", "column_map": mapping})
    assert imp.status_code == 200 and imp.json()["matched_rows"] == 2, imp.text

    ref = c.post(f"/machines/{mid}/risk/refresh")
    assert ref.status_code == 200, ref.text
    body = ref.json()
    assert body["spares_checked"] and body["storeroom_ids"] == [sid]
    by = {x["device_id"]: x for x in body["scores"]}
    assert set(by) == {d["id"] for d in devices}

    tgt = by[target["id"]]
    f = {x["name"]: x for x in tgt["factors"]}
    assert tgt["lifecycle_status"] == "end_of_life" and tgt["lifecycle_source_url"] == SRC
    assert tgt["failures"] == 2 and tgt["failure_downtime_minutes"] == 1600
    assert "cmms.csv row 2 (T-1)" in f["failure_frequency"]["reason"]
    assert f["failure_downtime"]["points"] == 10
    assert sum(x["points"] for x in tgt["factors"]) == tgt["score"]

    oth = by[other["id"]]
    spares = next(x for x in oth["factors"] if x["name"] == "spares")
    assert spares["reason"] == "2 exact spare(s) in stock" and oth["lifecycle_status"] == "unknown"
    assert body["machine"]["max_score"] == body["scores"][0]["score"]

    saved = c.get(f"/machines/{mid}/risk").json()
    assert saved == body and saved["computed_at"]

    again = c.post(f"/machines/{mid}/risk/refresh").json()      # deterministic
    assert {k: v for k, v in again.items() if k != "computed_at"} == \
        {k: v for k, v in body.items() if k != "computed_at"}
