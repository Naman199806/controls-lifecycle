"""E2E: PLC file + storeroom -> first alert scan (silent baseline) -> a confirmed lifecycle record
changes and a spare runs out -> second scan -> alerts with sources and an unread count -> mark read
-> weekly digest email (in-memory provider, nothing sent) once per week -> opt out -> no email.

Uses the in-memory store stand-ins (v3_harness + alerts_fake) so it runs without Postgres; the real
store and RLS are covered by packages/store/tests/test_alerts_db.py and the real scan->digest path by
services/worker/tests/test_jobs_alerts_db.py. The job kind and router are registered locally here.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

SRC = "https://vendor.example/notices/1756-L61"         # synthetic source
NOW = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)
CSV_HEAD = "Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n"


def stock(qty: int) -> bytes:
    return (CSV_HEAD + f"1756-IB16/A,16pt DC input,Rockwell Automation,{qty},A-01-02,1,450\n"
            "1756-ENBT/A,EtherNet/IP bridge,Rockwell Automation,1,A-01-03,1,1250\n").encode()


@pytest.fixture
def flow(monkeypatch, tmp_path):
    import jobqueue.client as jq
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps, jobs_alerts, local
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import alerts, jobs, machine_ingest, machines, plants, storerooms_v3
    from v3_harness import install_fake_store, make_client
    from alerts_fake import install_fake_alerts

    from documents_fake import install_fake_documents

    db = install_fake_store(monkeypatch)
    fake = install_fake_alerts(monkeypatch, db)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    monkeypatch.setattr(jobs_alerts, "_store_engine", lambda: object())
    # Local registration (api.main, jobqueue.KINDS and worker.local are lead-owned: integration notes).
    monkeypatch.setattr(jq, "KINDS", (*jq.KINDS, "scan_alerts", "send_alert_digest"))
    monkeypatch.setitem(local.TASKS, "scan_alerts", jobs_alerts.scan_alerts)
    monkeypatch.setitem(local.TASKS, "send_alert_digest", jobs_alerts.send_alert_digest)
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    outbox = jobs_alerts.MemoryEmailProvider()
    jobs_alerts.configure(provider=outbox, clock=lambda: NOW)
    client, who = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                              storerooms_v3.router, alerts.router)
    yield client, who, fake, outbox
    jobs_alerts.configure()
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def scan(c):
    r = c.post("/alerts/scan", json={})
    assert r.status_code == 202, r.text
    job = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "succeeded", job
    return job["result"]


def test_alerts_and_weekly_digest_end_to_end(flow):
    from jobqueue import submit
    from store.alerts import Recipient
    from v3_harness import principal

    c, who, fake, outbox = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Press 1", "criticality": 5}).json()["id"]
    data = (FIXTURES / "sample_controller.L5X").read_bytes()
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("sample_controller.L5X", data)})
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    devices = {d["device"]["catalog_number"]: d for d in c.get(f"/machines/{mid}/devices").json()["items"]}
    assert "1756-L61" in devices and "1756-IB16" in devices
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main storeroom"}).json()["id"]
    assert c.put(f"/storerooms/{sid}/items", files={"file": ("stock.csv", stock(2))}).status_code == 200
    fake.confirm_lifecycle("Rockwell Automation", "1756-L61", "active_mature", SRC)

    # First scan: everything is new, so it is recorded silently.
    first = scan(c)
    assert first["baseline"] is True and first["alerts_created"] == 0
    assert c.get("/alerts").json() == {"items": [], "next_cursor": None, "unread_count": 0}

    # The catalog gets a confirmed Discontinued record and the last input card is used.
    fake.confirm_lifecycle("Rockwell Automation", "1756-L61", "discontinued", SRC)
    assert c.put(f"/storerooms/{sid}/items", files={"file": ("stock.csv", stock(0))}).status_code == 200
    second = scan(c)
    assert second["by_kind"].get("lifecycle_change") == 1 and second["by_kind"].get("spare_zero") == 1
    assert scan(c)["alerts_created"] == 0                                    # same facts, no repeats

    page = c.get("/alerts").json()
    kinds = {a["kind"]: a for a in page["items"]}
    lc = kinds["lifecycle_change"]
    assert lc["source_url"] == SRC and lc["new_value"] == "discontinued" and lc["old_value"] == "active_mature"
    assert lc["device_id"] == devices["1756-L61"]["id"] and lc["machine_id"] == mid
    assert lc["title"] == "1756-L61 is now Discontinued"
    sp = kinds["spare_zero"]
    assert sp["storeroom_id"] == sid and sp["catalog_number"] == "1756-IB16/A" and sp["old_value"] == "2"
    if "risk_threshold" in kinds:
        assert kinds["risk_threshold"]["source_note"].startswith("Rule verdict: risk weights")
    total = len(page["items"])
    assert page["unread_count"] == total

    # Read state is per person.
    assert c.post("/alerts/read", json={"ids": [lc["id"]]}).json() == {"marked": 1, "unread": total - 1}
    assert c.get("/alerts/unread-count").json() == {"unread": total - 1}

    # Weekly digest: one email per person per week; the console/memory provider never really sends.
    me = principal()
    fake.members[me.tenant_id] = [Recipient(UUID(me.user_id), "planner@example.test")]
    jid = submit("send_alert_digest", {"tenant_name": "Acme Foods"}, request_id="r-digest", tenant_id=me.tenant_id)
    job = c.get(f"/jobs/{jid}").json()
    assert job["state"] == "succeeded" and job["result"]["sent"] == 1, job
    [msg] = outbox.outbox
    assert msg.to == "planner@example.test" and msg.subject == f"Acme Foods: {total} alerts this week"
    assert "1756-L61 is now Discontinued" in msg.text and f"Source: {SRC}" in msg.text
    assert "/alerts#digest" in msg.text
    again = submit("send_alert_digest", {"tenant_name": "Acme Foods"}, request_id="r-digest2", tenant_id=me.tenant_id)
    assert c.get(f"/jobs/{again}").json()["result"]["already_sent"] == 1 and len(outbox.outbox) == 1

    # Opting out stops next week's email.
    assert c.put("/alerts/preferences", json={"digest_opt_out": True}).json()["digest_opt_out"] is True
    from worker import jobs_alerts
    jobs_alerts.configure(provider=outbox, clock=lambda: NOW + timedelta(days=7))
    nxt = submit("send_alert_digest", {"tenant_name": "Acme Foods"}, request_id="r-digest3", tenant_id=me.tenant_id)
    assert c.get(f"/jobs/{nxt}").json()["result"]["recipients"] == 0 and len(outbox.outbox) == 1
