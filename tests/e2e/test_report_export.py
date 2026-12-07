"""E2E: plant -> line -> machine -> upload L5X -> storeroom CSV -> risk report (xlsx, pdf, json).

Uses the in-memory store stand-in from services/api/tests/v3_harness.py (no Postgres) and the
synthetic rule seed. The report is deterministic: risk from rules.score_device, replacement
candidates only with a cited rule verdict, no LLM. It never says a part is safe to install.
"""
from __future__ import annotations

import io
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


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
    from api.routes import jobs, machine_ingest, machines, plants, reports, storerooms_v3
    from api.routes.verdict import get_rules_dep
    from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

    from documents_fake import install_fake_documents

    install_fake_store(monkeypatch)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))

    # Until the store has a tenant-side lifecycle read: a synthetic lookup keyed by catalog number.
    status = {"1756-ENBT": "end_of_life", "1756-L61": "discontinued"}

    def lookup(s, stored):
        return {d.id: LifecycleFact(status=status[d.device.catalog_number],
                                    source_url="https://example.test/lifecycle", checked_on=date(2026, 11, 1))
                for d in stored if d.device.catalog_number in status}

    client, who = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                              storerooms_v3.router, reports.router)
    o = client.app.dependency_overrides
    o[get_rules_dep] = lambda: load_rules(include_synthetic=True)
    o[reports.get_report_date] = lambda: date(2026, 12, 7)
    o[reports.get_company_namer] = lambda: (lambda p: "Synthetic Foods Co")
    o[reports.get_lifecycle_lookup] = lambda: lookup
    yield client, who, principal(tenant=TENANT_B, user=USER_B)
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_risk_report_export_end_to_end(flow):
    from openpyxl import load_workbook

    c, who, other_tenant = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 3"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Filler 3", "criticality": 4}).json()["id"]

    r = c.post(f"/machines/{mid}/ingest",
               files={"file": ("sample_controller.L5X", (FIXTURES / "sample_controller.L5X").read_bytes())})
    assert r.status_code == 202, r.text
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"

    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main stores"}).json()["id"]
    r = c.put(f"/storerooms/{sid}/items",
              files={"file": ("storeroom_basic.csv", (FIXTURES / "storeroom_basic.csv").read_bytes())})
    assert r.status_code == 200, r.text

    # JSON model: what the web print page renders
    body = c.get(f"/machines/{mid}/report", params={"format": "json", "storeroom_id": sid}).json()
    rows = {d["device_name"]: d for d in body["devices"]}
    assert body["summary"]["spares_checked"] is True
    assert body["summary"]["end_of_life"] >= 1
    scores = [d["risk_score"] for d in body["devices"]]
    assert scores == sorted(scores, reverse=True)
    enet = rows["ENET_1"]  # series A installed, stock is series B: never counted as a spare
    assert enet["lifecycle"]["status"] == "end_of_life" and enet["spares_on_shelf"] == 0
    assert enet["candidates"] and enet["candidates"][0]["verdict_label"].startswith("Rule verdict: ")
    assert enet["candidates"][0]["citations"]

    # Excel
    r = c.get(f"/machines/{mid}/report", params={"format": "xlsx", "storeroom_id": sid})
    assert r.status_code == 200 and r.headers["content-type"] == XLSX
    assert "racklore-risk-plant-1-filler-3-2026-12-07.xlsx" in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Summary", "Devices", "Sources"]
    assert wb["Devices"].max_row == 1 + len(body["devices"])

    # PDF for the whole plant
    r = c.get(f"/plants/{pid}/report", params={"format": "pdf", "paper": "letter"})
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert "racklore-risk-plant-1-2026-12-07.pdf" in r.headers["content-disposition"]

    # Another tenant sees nothing
    who.current = other_tenant
    for path in (f"/plants/{pid}/report", f"/machines/{mid}/report"):
        r = c.get(path, params={"format": "pdf"})
        assert r.status_code == 404 and r.json()["error"]["code"] == "STORE_NOT_FOUND"
