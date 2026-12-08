"""E2E (brief 71): the guided pilot flow's API path, as the onboarding wizard calls it.

plant -> line -> machine -> PLC project upload -> "Your first report" counts from the plant report
JSON (machines, parts, End of Life, Discontinued, Unknown) -> "Request research" for machines with
Unknown parts via POST /machines/{id}/risk/refresh.

In-memory store stand-in (no Postgres), synthetic fixtures, no LLM, no network. Unknown means not
researched yet: the report never marks an Unknown part as safe.
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

AS_OF = datetime(2026, 12, 7, tzinfo=timezone.utc)


@pytest.fixture
def flow(monkeypatch, tmp_path):
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from rules import load_rules
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.reports import LifecycleFact
    from api.routes import jobs, machine_ingest, machines, plants, reports, risk, storerooms_v3
    from api.routes.verdict import get_rules_dep
    from documents_fake import install_fake_documents
    from risk_fake import install_fake_risk
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)
    install_fake_risk(monkeypatch, db)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))

    # Only two catalog numbers are researched; every other part must come back Unknown.
    status = {"1756-ENBT": "end_of_life", "1756-L61": "discontinued"}

    def lookup(s, stored):
        return {d.id: LifecycleFact(status=status[d.device.catalog_number],
                                    source_url="https://example.test/lifecycle", checked_on=date(2026, 11, 1))
                for d in stored if d.device.catalog_number in status}

    client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                            storerooms_v3.router, reports.router, risk.router)
    o = client.app.dependency_overrides
    o[get_rules_dep] = lambda: load_rules(include_synthetic=True)
    o[reports.get_report_date] = lambda: date(2026, 12, 7)
    o[reports.get_company_namer] = lambda: (lambda p: "Pilot Plastics")
    o[reports.get_lifecycle_lookup] = lambda: lookup
    o[risk.get_risk_clock] = lambda: (lambda: AS_OF)
    yield client
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_first_report_counts_and_research_request(flow):
    c = flow
    # Steps 1-2 of the wizard: plant and line (company creation is covered by test_tenant_onboarding_flow).
    pid = c.post("/plants", json={"name": "Dayton Molding"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Press line 1"}).json()["id"]

    # Step 3, PLC project card: new machine named after the file, then the upload.
    mid = c.post(f"/lines/{lid}/machines", json={"name": "sample_controller"}).json()["id"]
    r = c.post(f"/machines/{mid}/ingest",
               files={"file": ("sample_controller.L5X", (FIXTURES / "sample_controller.L5X").read_bytes())})
    assert r.status_code == 202, r.text
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"

    # Step 4: the counts come straight from the plant report JSON.
    report = c.get(f"/plants/{pid}/report", params={"format": "json"}).json()
    devices = report["devices"]
    statuses = [d["lifecycle"]["status"] for d in devices]
    counts = {
        "machines": report["summary"]["machines"],
        "parts": len(devices),
        "end_of_life": statuses.count("end_of_life"),
        "discontinued": statuses.count("discontinued"),
        "unknown": statuses.count("unknown"),
    }
    assert counts["machines"] == 1 and counts["parts"] > 2
    assert counts["end_of_life"] >= 1 and counts["discontinued"] >= 1
    assert counts["unknown"] == counts["parts"] - counts["end_of_life"] - counts["discontinued"] > 0
    assert counts["end_of_life"] == report["summary"]["end_of_life"]
    assert counts["discontinued"] == report["summary"]["discontinued"]
    for d in devices:
        if d["lifecycle"]["status"] == "unknown":
            # Unknown means not researched yet: no source claimed, never a verdict of safe.
            assert d["lifecycle"]["source_url"] is None
            assert "safe" not in d["lifecycle"]["label"].lower()

    # "Request research": the wizard re-checks each machine that has Unknown parts.
    unknown_machines = {d["machine"] for d in devices if d["lifecycle"]["status"] == "unknown"}
    assert unknown_machines == {"sample_controller"}
    r = c.post(f"/machines/{mid}/risk/refresh", json={})
    assert r.status_code == 200, r.text
    assert r.json()["machine_id"] == mid
