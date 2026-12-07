"""E2E: PLC file on a critical machine + storeroom import + a confirmed Discontinued record ->
GET /plants/{id}/spares/recommendations -> what to buy first, how many, and why -> CSV export.

Uses the in-memory store stand-ins (v3_harness + alerts_fake) so it runs without Postgres; the real
facts query is covered by packages/store/tests/test_alerts_db.py. The router is mounted locally
(api.main is lead-owned: integration note).
"""
from __future__ import annotations

import csv
import io
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

SRC = "https://vendor.example/notices/1756-L61"         # synthetic source
NOW = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)
STOCK = ("Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n"
         "1756-IB16/A,16pt DC input,Rockwell Automation,3,A-01-02,1,450\n"
         "1756-L61/A,ControlLogix 5561 (other series),Rockwell Automation,2,A-01-01,1,4200\n").encode()


@pytest.fixture
def flow(monkeypatch, tmp_path):
    import store
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import jobs, machine_ingest, machines, plants, spares, storerooms_v3
    from v3_harness import install_fake_store, make_client
    from alerts_fake import install_fake_alerts
    from documents_fake import install_fake_documents

    db = install_fake_store(monkeypatch)
    fake = install_fake_alerts(monkeypatch, db)

    class NoWorkOrders:
        def history_for_devices(self, s, device_ids):
            return {d: [] for d in device_ids}

    monkeypatch.setattr(store, "work_orders", NoWorkOrders(), raising=False)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    monkeypatch.setattr(spares, "_now", lambda: NOW)
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                            storerooms_v3.router, spares.router)
    yield client, fake
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_spares_recommendations_end_to_end(flow):
    c, fake = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Press 1", "criticality": 5}).json()["id"]
    data = (FIXTURES / "sample_controller.L5X").read_bytes()
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("sample_controller.L5X", data)})
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    devices = {d["device"]["catalog_number"]: d for d in c.get(f"/machines/{mid}/devices").json()["items"]}
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main storeroom"}).json()["id"]
    assert c.put(f"/storerooms/{sid}/items", files={"file": ("stock.csv", STOCK)}).status_code == 200
    fake.confirm_lifecycle("Rockwell Automation", "1756-L61", "discontinued", SRC)

    r = c.get(f"/plants/{pid}/spares/recommendations")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["policy_version"] == "spares-1.0.0" and body["as_of"] == "2026-12-09"
    items = {i["base_catalog_number"]: i for i in body["items"]}

    # The controller is Discontinued on a criticality-5 machine, and the shelf only has series A.
    l61 = items["1756-L61"]
    assert body["items"][0]["base_catalog_number"] == "1756-L61"  # most urgent first
    assert l61["priority"] == "critical" and l61["on_shelf"] == 0 and l61["mismatch_on_shelf"] == 2
    assert l61["target_qty"] == 2 and l61["shortfall"] == 2   # 1 installed, capped at 2 per installed unit
    assert l61["action"] == "Buy remaining stock or plan migration"
    assert l61["migration_device_id"] == devices["1756-L61"]["id"]
    assert any(SRC in x for x in l61["reasons"]) and any("counted as zero" in x for x in l61["reasons"])
    assert all("(source:" in x for i in body["items"] for x in i["reasons"])

    # Exact stock covers the input card.
    ib16 = items["1756-IB16"]
    assert ib16["on_shelf"] == 3 and ib16["shortfall"] == 0 and ib16["priority"] == "covered"

    t = body["totals"]
    assert t["lines"] == len(body["items"]) and t["shortfall"] == sum(i["shortfall"] for i in body["items"])

    # No substitute is ever named: no field for one, and no other catalog number in the advice.
    assert "1756-L71" not in r.text and not any("substitute" in k for k in l61)

    r = c.get(f"/plants/{pid}/spares/recommendations.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [x["catalog_number"] for x in rows] == [i["catalog_number"] for i in body["items"]]
    assert rows[0]["action"] == "Buy remaining stock or plan migration"
