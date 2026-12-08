"""E2E (brief 84): "add a sensor" -> which PLC input is free, how it is wired, and what to buy.

plant -> line -> machine -> upload the machine's L5X (worker parses it, devices land on the machine)
-> storeroom stock for the plant -> GET spare I/O (free channels read from the program's tags, aliases
and logic; whole-word access and inhibited cards stay "verify on site") -> POST a retrofit pack for a
catalog sensor on the suggested channel (sketch, cited PNP/NPN check, BOM with shelf stock, PLC change
note as documentation only) -> the printable PDF page.

Uses the in-memory store stand-ins (v3_harness, alerts_fake, documents_fake) so it runs without Postgres.
The router is mounted locally (api.main is lead-owned: integration note). No network, no LLM.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "packages" / "rules" / "tests" / "fixtures" / "retrofit_cell.L5X"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

STOCK = ("Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n"
         "SYN-IME18-08P,Inductive sensor M18,SICK AG,2,S-01-04,1,60\n"
         "SYN-TB-2.5,Feed-through terminal,Generic,50,E-02-01,10,1\n").encode()


@pytest.fixture
def flow(monkeypatch, tmp_path):
    import store
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore, configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from alerts_fake import install_fake_alerts
    from api.routes import jobs, machine_ingest, machines, plants, retrofit, storerooms_v3
    from documents_fake import FakeDocuments
    from v3_harness import ALL_SCOPES, install_fake_store, make_client, principal

    class Docs(FakeDocuments):
        """Adds lookup by id, which the retrofit loader uses to re-read the machine's L5X."""
        def get(self, s, doc_id):
            for (tenant, _), row in self.rows.items():
                if row.id == doc_id and tenant == str(s.tenant_id):
                    return row
            raise store.StoreNotFound("document not found")

    db = install_fake_store(monkeypatch)
    install_fake_alerts(monkeypatch, db)
    monkeypatch.setattr(store, "documents", Docs())
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    docs = LocalDocumentStore(tmp_path)
    deps.configure(documents=docs)
    configure_documents(docs)
    client, who = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                              storerooms_v3.router, retrofit.router)
    who.current = principal(scopes=ALL_SCOPES)
    yield client
    configure_documents(None)
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_retrofit_pack_end_to_end(flow):
    c = flow
    pid = c.post("/plants", json={"name": "Bottling plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 3"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Capper 1"}).json()["id"]

    r = c.post(f"/machines/{mid}/ingest", files={"file": ("retrofit_cell.L5X", FIXTURE.read_bytes())})
    assert r.status_code == 202, r.text
    assert c.get(f"/jobs/{r.json()['job_id']}").json()["state"] == "succeeded"
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main stores"}).json()["id"]
    assert c.put(f"/storerooms/{sid}/items", files={"file": ("stock.csv", STOCK)}).status_code == 200

    # 1. Which input is free: read from the program, never guessed
    io = c.get(f"/machines/{mid}/retrofit/io", params={"signal": "DI", "sensor_output": "pnp"})
    assert io.status_code == 200, io.text
    io = io.json()
    assert io["machine_name"] == "Capper 1"
    assert io["suggested"]["address"] == "Local:1:I.Data.2" and io["suggested"]["status"] == "free"
    cards = {x["name"]: x for x in io["cards"]}
    di1 = {ch["channel"]: ch for ch in cards["DI_Slot1"]["channel_list"]}
    assert di1[3]["status"] == "used" and di1[3]["used_by"] == ["Alias Guard_Closed"]
    assert cards["DI_Slot4"]["free"] == 0 and cards["DI_Slot5"]["free"] == 0     # word access, inhibited
    assert "verify on site" in io["note"]

    # 2. How it is wired + what to buy, for a catalog sensor on the suggested channel
    body = {"card": io["suggested"]["card"], "channel": io["suggested"]["channel"],
            "sensor_catalog_number": "SYN-IME18-08P", "tag_name": "Cap_Height_OK"}
    pack = c.post(f"/machines/{mid}/retrofit/pack", json=body)
    assert pack.status_code == 200, pack.text
    pack = pack.json()
    assert pack["header"] == "Draft for a qualified electrician. Verify against the machine's electrical drawings."
    assert pack["signal_ok"] is True
    sig = next(k for k in pack["checks"] if k["rule"] == "signal")
    assert sig["passed"] and "IEC 61131-2" in sig["source"]
    wires = {w["colour_code"]: w for w in pack["sketch"]["wires"]}
    assert wires["BK"]["pin"] == 4 and "Local:1:I.Data.2" in wires["BK"]["destination"]
    assert "<svg" in pack["svg"] and "Draft for a qualified electrician" in pack["svg"]
    bom = {b["item"]: b for b in pack["bom"]}
    assert bom["sensor"]["on_shelf_qty"] == 2 and bom["terminal"]["on_shelf_qty"] == 50
    assert bom["bracket"]["make_option"].startswith("/cad?template=")
    assert pack["plc_note"]["documentation_only"] is True
    assert "Alias for: Local:1:I.Data.2" in pack["plc_note"]["text"]
    assert pack["proposal_inputs"]["kind"] == "retrofit_pack"

    # 3. A used channel is refused; a PNP sensor on the sourcing card is drawn with a failed rule
    assert c.post(f"/machines/{mid}/retrofit/pack", json={**body, "channel": 0}).status_code == 422
    bad = c.post(f"/machines/{mid}/retrofit/pack", json={**body, "card": "DI_Slot6", "channel": 0}).json()
    assert bad["signal_ok"] is False

    # 4. Printable page
    pdf = c.post(f"/machines/{mid}/retrofit/pack/pdf", json=body)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
