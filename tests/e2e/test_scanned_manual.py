"""E2E (brief 332): a manual that is only pictures. Upload says how many pages have text; the worker reads the scans
with the real OCR engine (no AI: a model call would fail the test); each value waits for a person with its page and a
picture of the place; a person also adds a part and a fault code by hand from a page.

In-memory store stand-ins (services/api/tests); skipped only where Tesseract is not installed (CI sets REQUIRE_OCR)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "packages" / "parser" / "tests" / "documents"))

from parser.documents.scan import ocr_available  # noqa: E402

pytestmark = pytest.mark.skipif(not ocr_available() and not os.environ.get("REQUIRE_OCR"),
                                reason="Tesseract not installed")


@pytest.fixture
def flow(monkeypatch, tmp_path):
    import jobqueue.client
    import store
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps, jobs_manuals, jobs_scans, local
    from worker.app import app as celery_app

    from api.routes import jobs, machines, manuals, plants
    from troubleshoot_fake import install_fake_troubleshoot
    from v3_harness import ALL_SCOPES, install_fake_store, make_client, principal

    install_fake_store(monkeypatch)
    fake = install_fake_troubleshoot(monkeypatch, machine_get=lambda s, mid: store.machines.get(s, mid))
    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, manuals.JOB_KIND))
    monkeypatch.setattr(jobs_manuals, "_store_engine", lambda: object())
    monkeypatch.setattr(jobs_scans, "_store_engine", lambda: object())
    monkeypatch.setattr(jobs_scans, "BATCH_PAGES", 2)          # several runs, as a long scan takes
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(local.dispatch)

    def no_ai():
        raise AssertionError("reading a scan must not ask an AI model")

    deps.configure(documents=LocalDocumentStore(tmp_path), llm_factory=no_ai)
    client, who = make_client(plants.router, machines.router, jobs.router, manuals.router)
    who.current = principal(scopes=ALL_SCOPES | {"review:read", "review:write", "jobs:read", "ai:use"})
    yield client, fake
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_scanned_manual_to_confirmed_values(flow):
    from scan_pdfs import scanned_manual

    c, fake = flow
    pid = c.post("/plants", json={"name": "Sample plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "CP-200 cap press"}).json()["id"]

    r = c.post(f"/machines/{mid}/manuals", files={"file": ("sample scan.pdf", scanned_manual(), "application/pdf")})
    assert r.status_code == 202, r.text
    status = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert status["state"] == "succeeded", status
    result = status["result"]
    assert (result["text_pages"], result["scan_pages"]) == (0, 4)

    (manual,) = c.get(f"/machines/{mid}/manuals").json()["items"]
    assert (manual["scan_state"], manual["scan_done"], manual["scan_failed"], manual["proposed"]) == ("done", 4, 0, 3)
    assert manual["codes_found"] == 2

    rows = c.get(f"/machines/{mid}/manual-parts").json()["items"]
    by_pn = {x["part_number"]: x for x in rows}
    assert set(by_pn) == {"1756-IB16", "CP-200-GRP-01", "BLT-5521-A"}
    assert all(x["status"] == "proposed" and x["from_scan"] and x["page"] == 2 and 0 < x["ocr_confidence"] <= 1
               for x in rows)
    picture = c.get(f"/machines/{mid}/manual-values/{by_pn['1756-IB16']['id']}/picture").json()["image"]
    assert picture.startswith("data:image/png;base64,iVBOR")

    # nothing is in the spare-parts list until a person says yes, then the usual rules apply
    assert c.get(f"/machines/{mid}/manual-parts", params={"status": "confirmed"}).json()["items"] == []
    ok = c.post(f"/machines/{mid}/manual-parts/{by_pn['1756-IB16']['id']}/confirm", json={})
    assert ok.status_code == 200 and ok.json()["manufacturer"] == "Rockwell Automation"
    assert c.post(f"/machines/{mid}/manual-parts/{by_pn['BLT-5521-A']['id']}/confirm", json={}).status_code == 422

    # by hand, from a page of the same manual
    doc = manual["document_id"]
    assert c.get(f"/machines/{mid}/manuals/{doc}/pages/2").json()["scanned"] is True
    added = c.post(f"/machines/{mid}/manuals/{doc}/parts",
                   json={"page": 2, "part_number": "LS-4471", "manufacturer": "Sick"})
    assert added.status_code == 201 and added.json()["origin"] == "hand" and added.json()["page"] == 2
    code = c.post(f"/machines/{mid}/manuals/{doc}/fault-codes",
                  json={"page": 3, "code": "E-200", "meaning": "Sample fault typed from the page"})
    assert code.status_code == 201, code.text
    assert code.json()["page"] == 3
