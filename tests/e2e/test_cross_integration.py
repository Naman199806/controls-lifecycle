"""E2E (brief 90): one part, one answer, on every screen.

A technician asks the troubleshooting assistant about a capper whose cap-height sensor stopped switching ->
the answer lists the sensor as a part that may be needed, with its shelf count -> POST /parts/availability
for that part (the shared PartAvailability component's one call per screen) says where it is: "2 in
Storeroom A (bin S-01-04)", "1 at Akron plant", installed on the capper, lifecycle with its source, lead
time from the datasheet -> "Find alternative" runs Select a part for the plant: every candidate's shelf
count equals what availability says for it -> the improvement-proposal facts cite the same shelf count ->
the retrofit pack BOM for the sensor shows the same stock. Zero stock is explicit, never hidden.

In-memory store stand-ins (services/api/tests: v3_harness, alerts_fake, troubleshoot_fake,
availability_fake) so it runs without Postgres; the availability SQL is covered by
packages/store/tests/test_availability_db.py. Routers are mounted locally (api.main is lead-owned:
integration note). FakeLLM only, no network.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "packages" / "rules" / "tests" / "fixtures" / "retrofit_cell.L5X"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

SENSOR = "SYN-IME18-08P"
SRC = "https://vendor.example/lifecycle/SYN-IME18-08P"     # synthetic source
STOCK = ("Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n"
         f"{SENSOR},Inductive sensor M18,SICK AG,2,S-01-04,1,60\n"
         "SYN-TB-2.5,Feed-through terminal,Generic,50,E-02-01,10,1\n").encode()
AKRON_STOCK = ("Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n"
               f"{SENSOR},Inductive sensor M18,SICK AG,1,A-4,,60\n").encode()


def troubleshoot_reply():
    from ai.core.llm import LLMResponse, Usage

    body = {"causes": [], "checks": [], "fix_steps": [], "parts": [SENSOR], "not_covered": None}
    return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(300, 40))


@pytest.fixture
def world(monkeypatch, tmp_path):
    import store
    from ai.core.fake import FakeLLM
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore, configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from alerts_fake import install_fake_alerts
    from api.routes import (
        availability, jobs, machine_ingest, machines, plants, retrofit, selection, storerooms_v3, troubleshoot,
    )
    from availability_fake import install_fake_availability
    from documents_fake import FakeDocuments
    from troubleshoot_fake import install_fake_troubleshoot, key_part
    from v3_harness import ALL_SCOPES, FakeSession, install_fake_store, make_client, principal

    class Docs(FakeDocuments):
        def get(self, s, doc_id):
            for (tenant, _), row in self.rows.items():
                if row.id == doc_id and tenant == str(s.tenant_id):
                    return row
            raise store.StoreNotFound("document not found")

    db = install_fake_store(monkeypatch)
    alerts = install_fake_alerts(monkeypatch, db)
    install_fake_availability(monkeypatch, db, alerts)
    ts = install_fake_troubleshoot(monkeypatch, machine_get=lambda s, mid: store.machines.get(s, mid))
    monkeypatch.setattr(store, "documents", Docs())

    def plant_storeroom_ids(s, machine_id):
        m = store.machines.get(s, machine_id)
        plant_id = store.lines.get(s, m.line_id).plant_id
        return [r.id for r in db.visible(s, "storeroom") if str(r.plant_id) == str(plant_id)]

    store.risk_scores.plant_storeroom_ids = plant_storeroom_ids
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    docs = LocalDocumentStore(tmp_path)
    deps.configure(documents=docs)
    configure_documents(docs)
    client, who = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                              storerooms_v3.router, retrofit.router, troubleshoot.router, selection.router,
                              availability.router)
    who.current = principal(scopes=ALL_SCOPES | {"ai:use", "jobs:read"})
    client.app.dependency_overrides[troubleshoot.get_troubleshoot_llm] = lambda: FakeLLM([troubleshoot_reply()])
    session = FakeSession(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    yield client, alerts, ts, key_part, session
    configure_documents(None)
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def availability_of(c, catalog_numbers, plant_id):
    r = c.post("/parts/availability", json={"catalog_numbers": catalog_numbers, "plant_id": plant_id})
    assert r.status_code == 200, r.text
    return {i["catalog_number"]: i for i in r.json()["items"]}


def test_one_part_same_answer_across_features(world):
    c, alerts, ts, key_part, session = world
    pid = c.post("/plants", json={"name": "Bottling plant"}).json()["id"]
    akron = c.post("/plants", json={"name": "Akron plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 3"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Capper 1"}).json()["id"]
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("retrofit_cell.L5X", FIXTURE.read_bytes())})
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Storeroom A"}).json()["id"]
    assert c.put(f"/storerooms/{sid}/items", files={"file": ("stock.csv", STOCK)}).status_code == 200
    aid = c.post(f"/plants/{akron}/storerooms", json={"name": "Akron stores"}).json()["id"]
    assert c.put(f"/storerooms/{aid}/items", files={"file": ("akron.csv", AKRON_STOCK)}).status_code == 200
    alerts.confirm_lifecycle("SICK AG", SENSOR, "active_mature", SRC, date(2026, 12, 1))
    ts.key_parts[mid] = [key_part(SENSOR, "Cap height sensor", "SICK AG")]

    # 1. Troubleshoot: "parts that may be needed" with the plant's shelf count
    ans = c.post(f"/machines/{mid}/troubleshoot", json={"question": "Cap height sensor is not switching"})
    assert ans.status_code == 200, ans.text
    [part] = [p for p in ans.json()["parts"] if p["catalog_number"] == SENSOR]
    assert part["qty_on_shelf"] == 2

    # 2. The shared availability call for that part: same number, where it is, other plants, installed on
    av = availability_of(c, [part["catalog_number"]], pid)[SENSOR]
    assert av["on_shelf_total"] == part["qty_on_shelf"] == 2
    assert av["summary"] == "2 in Storeroom A (bin S-01-04)"
    assert av["other_plants_summary"] == "1 at Akron plant"
    assert av["lifecycle"]["status"] == "active_mature" and av["lifecycle"]["source_url"] == SRC
    assert av["lead_time"]["days"] == 3 and av["lead_time"]["source"].startswith("https://datasheets.example/")
    assert av["spare_policy"]["min_qty"] == 1

    # 3. "Find alternative": Select a part for the same plant. Every candidate agrees with availability.
    req = {"sensing": "inductive", "sensing_range_mm": 4, "output": "pnp"}
    sel = c.post("/selection/match", json={"requirement": req, "plant_id": pid, "limit": 5})
    assert sel.status_code == 200, sel.text
    results = sel.json()["best"] + sel.json()["others"]
    assert SENSOR in [x["catalog_number"] for x in results]
    avs = availability_of(c, [x["catalog_number"] for x in results], pid)
    for x in results:
        a = avs[x["catalog_number"]]
        assert a["on_shelf_total"] == x["on_shelf_qty"], x["catalog_number"]
        assert (a["lead_time"] or {}).get("days") == x["lead_time_days"], x["catalog_number"]
        if a["on_shelf_total"] == 0:                             # zero is said, never hidden
            assert a["summary"].startswith("None in stock: ")

    # 4. The improvement-proposal facts cite the same shelf count for the part
    from api.routes.proposals import load_machine_facts
    from uuid import UUID
    _, facts = load_machine_facts(session, UUID(mid), None)
    [src] = [s for s in facts.sources if s.id == f"part:{SENSOR}"]
    assert src.detail.endswith(f"{av['on_shelf_total']} on the shelf")

    # 5. The retrofit pack BOM shows the same stock for the sensor
    io = c.get(f"/machines/{mid}/retrofit/io", params={"signal": "DI", "sensor_output": "pnp"}).json()
    pack = c.post(f"/machines/{mid}/retrofit/pack", json={
        "card": io["suggested"]["card"], "channel": io["suggested"]["channel"],
        "sensor_catalog_number": SENSOR, "tag_name": "Cap_Height_OK"})
    assert pack.status_code == 200, pack.text
    bom = {b["catalog_number"]: b for b in pack.json()["bom"]}
    assert bom[SENSOR]["on_shelf_qty"] == av["on_shelf_total"]
    assert pack.json()["proposal_inputs"]["kind"] == "retrofit_pack"

    # 6. Without a plant, every storeroom counts (2 + 1); still no "compatible" claim anywhere
    everywhere = availability_of(c, [SENSOR], None)[SENSOR]
    assert everywhere["on_shelf_total"] == 3
    assert "compatible" not in json.dumps(everywhere).lower()
