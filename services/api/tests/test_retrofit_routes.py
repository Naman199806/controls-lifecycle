"""Retrofit routes (brief 84) on in-memory stand-ins: spare I/O, pack (sketch + BOM + PLC note), PDF.

The router is mounted on a local app (api.main is lead-owned: integration note). No network, no LLM.
"""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

import store
from api.routes import retrofit
from parser import analyze_logic
from rules import selection, spare_io
from v3_harness import TENANT_B, FakeSession, install_fake_store, make_client, principal

FIX = Path(__file__).parent / "fixtures" / "retrofit_cell.L5X"
MID = uuid.UUID("00000000-0000-0000-0000-000000000084")


def fake_io(site=None) -> retrofit.MachineIo:
    lm = analyze_logic(FIX)
    return retrofit.MachineIo(machine_id=MID, machine_name="Capper 1", plant_id=None,
                              cards=spare_io.cards_from_devices(lm.devices), usage=spare_io.usage_from_logic(lm),
                              site=site or selection.SiteContext())


@pytest.fixture
def api(monkeypatch):
    install_fake_store(monkeypatch)
    client, who = make_client(retrofit.router)
    who.current = principal(scopes=frozenset({"plant:read"}))
    state = {"io": fake_io()}
    client.app.dependency_overrides[retrofit.get_machine_loader] = lambda: (lambda p, mid: state["io"])
    yield client, who, state
    client.app.dependency_overrides.clear()


def pack_body(**kw):
    body = {"card": "DI_Slot1", "channel": 2, "sensor_catalog_number": "SYN-IME18-08P"}
    body.update(kw)
    return body


# ---- sensors and spare I/O ----------------------------------------------------------------------

def test_sensor_options_skip_discontinued(api):
    c, _, _ = api
    b = c.get("/retrofit/sensors").json()
    cats = {s["catalog_number"] for s in b["sensors"]}
    assert "SYN-IME18-08P" in cats and "SYN-3RG46-M18" not in cats         # Discontinued left out
    assert b["synthetic_catalog"] is True and "pnp" in b["outputs"] and "m12_4" in b["connectors"]


def test_spare_io_lists_cards_and_suggests(api):
    c, _, _ = api
    r = c.get(f"/machines/{MID}/retrofit/io", params={"signal": "DI", "sensor_output": "pnp"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["machine_name"] == "Capper 1" and b["counts"]["cards"] == 6
    assert b["suggested"] == {"card": "DI_Slot1", "channel": 2, "address": "Local:1:I.Data.2", "status": "free"}
    di4 = next(x for x in b["cards"] if x["name"] == "DI_Slot4")
    assert di4["free"] == 0 and di4["verify"] == 16
    assert [u["name"] for u in b["unknown_modules"]] == ["Weigher"]


def test_spare_io_rejects_bad_signal(api):
    c, _, _ = api
    assert c.get(f"/machines/{MID}/retrofit/io", params={"signal": "XX"}).status_code == 422


def test_scope_is_required(api):
    c, who, _ = api
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/machines/{MID}/retrofit/io").status_code == 403
    assert c.post(f"/machines/{MID}/retrofit/pack", json=pack_body()).status_code == 403


# ---- pack ---------------------------------------------------------------------------------------

def test_pack_from_catalog_sensor(api):
    c, _, state = api
    state["io"] = fake_io(selection.SiteContext(shelf=[selection.ShelfItem(catalog_number="SYN-IME18-08P",
                                                                           quantity=2, location="Main stores")]))
    r = c.post(f"/machines/{MID}/retrofit/pack", json=pack_body(tag_name="Cap_Height_OK"))
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["header"].startswith("Draft for a qualified electrician")
    assert b["signal_ok"] is True and b["channel"]["address"] == "Local:1:I.Data.2"
    assert b["svg"].startswith("<svg") and "Local:1:I.Data.2" in b["svg"]
    assert b["bom"][0]["on_shelf_qty"] == 2
    assert b["plc_note"]["documentation_only"] is True and "Alias for: Local:1:I.Data.2" in b["plc_note"]["text"]
    pi = b["proposal_inputs"]
    assert pi["kind"] == "retrofit_pack" and pi["sensor"] == "SYN-IME18-08P" and pi["channel"] == 2
    assert pi["machine_id"] == str(MID) and len(pi["bom"]) == len(b["bom"])


def test_pack_from_typed_sensor(api):
    c, _, _ = api
    sensor = {"catalog_number": "ACME-PX-1", "manufacturer": "Acme", "output": "npn", "supply_v": [10, 30],
              "connector": "m8_3", "from_catalog": True}
    b = c.post(f"/machines/{MID}/retrofit/pack", json={"card": "DI_Slot6", "channel": 0, "sensor": sensor}).json()
    assert b["signal_ok"] is True and b["sensor"]["from_catalog"] is False          # typed stays typed
    assert b["bom"][0]["lifecycle_from"] == "typed"


def test_pack_mismatch_is_drawn_with_a_failed_rule(api):
    c, _, _ = api
    b = c.post(f"/machines/{MID}/retrofit/pack", json=pack_body(card="DI_Slot6")).json()  # PNP on sourcing
    assert b["signal_ok"] is False and any(not k["passed"] for k in b["checks"])
    assert any("Does not fit" in w for w in b["warnings"])


@pytest.mark.parametrize("body,needle", [
    (pack_body(channel=0), "already used"),
    (pack_body(card="Nope"), "not a known I/O card"),
    (pack_body(card="Weigher"), "not a known I/O card"),
    (pack_body(sensor_catalog_number="SYN-NOPE"), "not in the sensor spec catalog"),
    (pack_body(tag_name="bad name"), "Tag name"),
])
def test_pack_refusals(api, body, needle):
    c, _, _ = api
    r = c.post(f"/machines/{MID}/retrofit/pack", json=body)
    assert r.status_code == 422 and needle in r.text


def test_pack_needs_exactly_one_sensor(api):
    c, _, _ = api
    both = pack_body(sensor={"catalog_number": "X", "output": "pnp"})
    assert c.post(f"/machines/{MID}/retrofit/pack", json=both).status_code == 422
    neither = {"card": "DI_Slot1", "channel": 2}
    assert c.post(f"/machines/{MID}/retrofit/pack", json=neither).status_code == 422


def test_pack_pdf(api):
    c, _, _ = api
    r = c.post(f"/machines/{MID}/retrofit/pack/pdf", json=pack_body())
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert b"Draft for a qualified electrician" in r.content and b"Local:1:I.Data.2" in r.content
    assert 'filename="retrofit-DI_Slot1-ch2.pdf"' in r.headers["content-disposition"]


# ---- the real loader on fakes ---------------------------------------------------------------------

class FakeDocs:
    def __init__(self):
        self.rows = {}

    def add(self, kind, ref):
        row = SimpleNamespace(id=uuid.uuid4(), kind=kind, storage_ref=ref)
        self.rows[row.id] = row
        return row

    def get(self, s, doc_id):
        if doc_id not in self.rows:
            raise store.StoreNotFound("document not found")
        return self.rows[doc_id]


def test_load_machine_io_reads_the_l5x_and_isolates_tenants(monkeypatch, tmp_path):
    from jobqueue.documents import LocalDocumentStore, configure_documents

    install_fake_store(monkeypatch)
    docs = FakeDocs()
    monkeypatch.setattr(store, "documents", docs, raising=False)
    monkeypatch.setattr(store, "alerts", SimpleNamespace(scan_facts=lambda s: (_ for _ in ()).throw(RuntimeError())),
                        raising=False)
    p = principal()
    s = FakeSession(p.tenant_id, p.user_id)
    pid = store.plants.create(s, "Plant").id
    lid = store.lines.create(s, pid, "Line").id
    mid = store.machines.create(s, lid, "Capper 1").id
    raw = FIX.read_bytes()
    ref = hashlib.sha256(raw).hexdigest()
    configure_documents(LocalDocumentStore(tmp_path))
    try:
        LocalDocumentStore(tmp_path).put(ref, p.tenant_id, raw)
        doc = docs.add("l5x", ref)
        store.devices.upsert_from_ingest(s, mid, doc.id, analyze_logic(raw).devices)
        mio = retrofit.load_machine_io(s, mid, p.tenant_id)
        assert mio.machine_name == "Capper 1" and mio.plant_id == pid
        assert mio.usage is not None and mio.usage.has_tag_data
        rep = spare_io.find_spare_io(mio.cards, mio.usage)
        assert rep.suggested.address == "Local:1:I.Data.2"
        # No L5X on file: every channel is verify on site
        bare = store.machines.create(s, lid, "Press 2").id
        store.devices.upsert_from_ingest(s, bare, None, analyze_logic(raw).devices)
        rep2 = spare_io.find_spare_io(*(lambda m: (m.cards, m.usage))(retrofit.load_machine_io(s, bare, p.tenant_id)))
        assert rep2.counts.free == 0 and rep2.suggested is None
        with pytest.raises(store.StoreNotFound):
            retrofit.load_machine_io(FakeSession(TENANT_B, p.user_id), mid, TENANT_B)
    finally:
        configure_documents(None)
