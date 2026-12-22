"""E2E (brief 66): machine without PLC files -> OEM manual PDF -> rules + AI rows -> review -> spare-parts list.

Upload -> job extract_manual_parts (worker, in-process) -> parts-table rows (rules) and AI proposals for
the leftover lines, each citing page and exact line -> a person confirms or rejects each row -> the
confirmed rows are the machine's spare-parts list, as catalog parts with full manufacturer names.
FakeLLM only, synthetic PDF (reportlab), in-memory store stand-ins (services/api/tests).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "packages" / "parser" / "tests" / "documents"))

BELT = "Replace the drive belt (order no. BLT-5521-A, 1 pc) every 2000 hours."
CURTAIN = "The light curtain receiver uses part SICK C4P-EA06030A00 as spare."


def ai_reply():
    from ai.core.llm import LLMResponse, Usage

    parts = [
        {"page": 4, "line": 2, "quote": BELT, "part_number": "BLT-5521-A", "description": "Drive belt",
         "quantity": 1, "manufacturer": None, "confidence": 0.8},
        {"page": 4, "line": 3, "quote": CURTAIN, "part_number": "C4P-EA06030A00",
         "description": "Light curtain receiver", "quantity": None, "manufacturer": "Sick", "confidence": 0.85},
        # Invented: not on the page. The post-checks drop it before anything reaches the queue.
        {"page": 4, "line": 3, "quote": "Spare fuse FU-10A", "part_number": "FU-10A", "confidence": 0.9},
    ]
    return LLMResponse(text=json.dumps({"parts": parts}), model="fake-model-1", usage=Usage(900, 120))


@pytest.fixture
def flow(monkeypatch, tmp_path):
    import jobqueue.client
    import store
    from ai.core.fake import FakeLLM
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps, jobs_manuals, local
    from worker.app import app as celery_app

    from api.routes import jobs, machines, manuals, plants
    from manuals_fake import install_fake_manuals
    from v3_harness import ALL_SCOPES, install_fake_store, make_client, principal

    install_fake_store(monkeypatch)
    fake = install_fake_manuals(monkeypatch, machine_ok=lambda s, mid: store.machines.get(s, mid))
    # Integration notes: register the kind and the in-process task until the lead-owned files do.
    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, manuals.JOB_KIND))
    monkeypatch.setitem(local.TASKS, manuals.JOB_KIND, jobs_manuals.extract_manual_parts)
    monkeypatch.setattr(jobs_manuals, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(local.dispatch)
    llm = FakeLLM([ai_reply(), ai_reply()])
    deps.configure(documents=LocalDocumentStore(tmp_path), llm_factory=lambda: llm)
    client, who = make_client(plants.router, machines.router, jobs.router, manuals.router)
    who.current = principal(scopes=ALL_SCOPES | {"review:read", "review:write", "jobs:read", "ai:use"})
    yield client, fake, llm
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_manual_to_reviewed_spare_parts_list(flow):
    from manual_pdfs import servo_press_manual

    c, fake, llm = flow
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "SP-200 servo press"}).json()["id"]

    # 1. Upload the OEM manual: a background job reads it.
    r = c.post(f"/machines/{mid}/manuals", files={"file": ("SP-200 manual.pdf", servo_press_manual(), "application/pdf")})
    assert r.status_code == 202, r.text
    job = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "succeeded", job
    res = job["result"]
    assert (res["rule_rows"], res["ai_rows"], res["ai_dropped"], res["ai_status"]) == (6, 2, 1, "used")

    # The AI saw only the lines the rules could not read, and was told not to judge compatibility.
    prompt = llm.calls[0]["messages"][0].text
    assert BELT in prompt and "1756-IB16" not in prompt
    assert fake.usage and fake.usage[0]["feature"] == "manual_parts"

    # 2. Every row waits in the review queue with its page and the exact line.
    rows = c.get(f"/machines/{mid}/manual-parts").json()["items"]
    assert len(rows) == 8 and all(x["status"] == "proposed" for x in rows)
    by_pn = {x["part_number"]: x for x in rows}
    assert by_pn["1756-L61/B"]["label"] == "Read from parts table · needs review"
    assert by_pn["BLT-5521-A"]["label"] == "AI suggestion · needs review" and by_pn["BLT-5521-A"]["quote"] == BELT
    assert "FU-10A" not in by_pn
    assert all(x["part_number"].split()[0] in x["quote"] for x in rows)
    (manual,) = c.get(f"/machines/{mid}/manuals").json()["items"]
    assert (manual["filename"], manual["proposed"]) == ("SP-200 manual.pdf", 8)

    # 3. The page link opens that page's text, with the quoted line on it.
    page = c.get(f"/machines/{mid}/manuals/{manual['document_id']}/pages/4").json()
    assert page["page_count"] == 4 and page["lines"][1] == BELT

    # 4. A person decides. Rules and AI rows alike need a person; the AI row needs a manufacturer.
    ok = c.post(f"/machines/{mid}/manual-parts/{by_pn['1756-L61/B']['id']}/confirm", json={})
    assert ok.status_code == 200 and ok.json()["manufacturer"] == "Rockwell Automation"
    belt = f"/machines/{mid}/manual-parts/{by_pn['BLT-5521-A']['id']}"
    assert c.post(f"{belt}/confirm", json={}).status_code == 422          # manual names no manufacturer
    assert c.post(f"{belt}/confirm", json={"manufacturer": "Optibelt"}).status_code == 200
    curtain = f"/machines/{mid}/manual-parts/{by_pn['C4P-EA06030A00']['id']}"
    assert c.post(f"{curtain}/confirm", json={}).json()["manufacturer"] == "SICK"
    gripper = f"/machines/{mid}/manual-parts/{by_pn['SP-200-GRP-01']['id']}"
    assert c.post(f"{gripper}/reject", json={"reason": "OEM-only assembly, not stocked"}).status_code == 200

    # 5. The machine's spare-parts list: confirmed rows as catalog parts.
    spares = c.get(f"/machines/{mid}/manual-parts", params={"status": "confirmed"}).json()["items"]
    assert sorted((x["manufacturer"], x["catalog_number"], x["series"]) for x in spares) == [
        ("Optibelt", "BLT-5521-A", None), ("Rockwell Automation", "1756-L61", "B"),
        ("SICK", "C4P-EA06030A00", None)]
    assert all(x["catalog_part_id"] for x in spares)
    (manual,) = c.get(f"/machines/{mid}/manuals").json()["items"]
    assert (manual["proposed"], manual["confirmed"], manual["rejected"]) == (4, 3, 1)

    # 6. Re-uploading the same manual queues nothing twice.
    r = c.post(f"/machines/{mid}/manuals", files={"file": ("again.pdf", servo_press_manual(), "application/pdf")})
    again = c.get(f"/jobs/{r.json()['job_id']}").json()["result"]
    assert (again["rule_rows"], again["ai_rows"], again["duplicates"]) == (0, 0, 6)  # rejected stays rejected
