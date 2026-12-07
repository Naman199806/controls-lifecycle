"""E2E (brief 53): plant -> machine -> L5X devices -> CMMS work-order CSV import -> failure history -> risk.

Read-only toward plant systems: the CMMS export is imported, never written back. Uses the in-memory
store stand-ins (services/api/tests); the real store is covered by test_work_orders_db.py.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)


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

    from api.routes import jobs, machine_ingest, machines, plants, work_orders
    from documents_fake import install_fake_documents
    from v3_harness import install_fake_store, make_client
    from work_orders_fake import FakeWorkOrders

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "work_orders", FakeWorkOrders(db), raising=False)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                            work_orders.router)  # work_orders: until main.py registers it
    yield client
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_work_orders_import_to_failure_aware_risk(flow):
    from parser import Device
    from rules.risk import failure_history, score_device

    c = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Press 1"}).json()["id"]
    r = c.post(f"/machines/{mid}/ingest",
               files={"file": ("sample_controller.L5X", (FIXTURES / "sample_controller.L5X").read_bytes())})
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    devices = c.get(f"/machines/{mid}/devices").json()["items"]
    target = devices[0]
    cat = target["device"]["raw_catalog_number"]

    # A generic CMMS export: preview asks for a mapping, then imports with it.
    csv = ("Ticket,Opened,Machine,Part,Kind,Minutes down\n"
           f"T-1,2025-06-01,PRESS-01,{cat},repair,600\n"
           f"T-2,2026-02-01,Press 1,{cat},repair,1000\n"
           "T-3,2026-03-01,Press 1,,preventive,240\n"
           "T-4,2026-04-01,Bakery oven,,repair,30\n"
           "T-5,not a date,Press 1,,repair,30\n").encode()
    mapping = ('{"external_id":"Ticket","opened_at":"Opened","asset_ref":"Machine","part_ref":"Part",'
               '"type":"Kind","downtime_minutes":"Minutes down"}')
    pv = c.post("/work-orders/preview", files={"file": ("cmms.csv", csv, "text/csv")}).json()
    assert pv["needs_mapping"] and pv["detected_format"] is None and len(pv["rows"]) == 5
    pv = c.post("/work-orders/preview", files={"file": ("cmms.csv", csv, "text/csv")},
                data={"format": "generic", "column_map": mapping}).json()
    assert not pv["needs_mapping"] and pv["valid_rows"] == 4 and pv["rejected"][0]["row"] == 6

    imp = c.post("/work-orders/import", files={"file": ("cmms.csv", csv, "text/csv")},
                 data={"format": "generic", "column_map": mapping})
    assert imp.status_code == 200, imp.text
    imp = imp.json()
    assert (imp["imported_rows"], imp["rejected_rows"], imp["matched_rows"]) == (4, 1, 3)

    hist = c.get(f"/devices/{target['id']}/work-orders").json()["items"]
    assert sorted(w["external_id"] for w in hist) == ["T-1", "T-2"]
    assert all(w["source_file"] == "cmms.csv" and w["source_row"] for w in hist)
    assert len(c.get(f"/machines/{mid}/work-orders").json()["items"]) == 3

    unmatched = c.get("/work-orders/unmatched").json()["items"]
    assert [w["external_id"] for w in unmatched] == ["T-4"]
    m = c.put(f"/work-orders/{unmatched[0]['id']}/match", json={"machine_id": mid})
    assert m.status_code == 200 and m.json()["match_status"] == "manual"

    # Failure-aware risk: the device with history scores higher, with cited reasons;
    # a device without history keeps exactly today's score.
    orders = [SimpleNamespace(opened_at=datetime.fromisoformat(w["opened_at"]), is_failure=w["is_failure"],
                              downtime_minutes=w["downtime_minutes"], source_row=w["source_row"],
                              external_id=w["external_id"], source_file=w["source_file"]) for w in hist]
    h = failure_history(orders, as_of=AS_OF)
    assert (h.failures, h.downtime_minutes) == (2, 1600)
    dev = Device(**target["device"])
    base = score_device(dev, "active", None)
    with_history = score_device(dev, "active", None, failure_history=h)
    assert with_history.score == base.score + 5 + 10
    reasons = {f.name: f.reason for f in with_history.factors}
    assert "cmms.csv row 2 (T-1)" in reasons["failure_frequency"]
    assert "cmms.csv" in reasons["failure_downtime"]
    other = Device(**devices[1]["device"])
    assert score_device(other, "active", None, failure_history=failure_history([], as_of=AS_OF)).score == \
        score_device(other, "active", None).score
