"""E2E (brief 79): an engineer describes a sensor need in plain words -> AI proposes the requirement
(FakeLLM, every field quoted) -> the engineer edits one field -> fixed rules match the synthetic spec
sheets against it, preferring what this plant already has on the shelf and on other machines, and
leaving out what a confirmed lifecycle record says is Discontinued.

Uses the in-memory store stand-ins (v3_harness + alerts_fake) so it runs without Postgres. The router
is mounted locally (api.main is lead-owned: integration note).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

NEED = "Detect clear PET bottle, 2 m/s, 50 mm gap, washdown, 24 VDC PNP, M12"
NOTICE = "https://vendor.example/notices/SYN-PZ-CLRW"           # synthetic source
STOCK = ("Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n"
         "SYN-O5G-CLR,Clear-object sensor,ifm electronic,2,S-04-01,1,210\n"
         "SYN-E3Z-CLR,Clear-object sensor NPN,Omron,6,S-04-02,1,150\n").encode()


@pytest.fixture
def flow(monkeypatch):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage
    from api.routes import plants, selection, storerooms_v3
    from v3_harness import ALL_SCOPES, install_fake_store, make_client, principal
    from alerts_fake import install_fake_alerts

    db = install_fake_store(monkeypatch)
    fake = install_fake_alerts(monkeypatch, db)
    fields = [
        {"name": "clear_objects", "value": True, "quote": "clear PET bottle"},
        {"name": "object_speed_m_s", "value": 2, "quote": "2 m/s"},
        {"name": "object_gap_mm", "value": 50, "quote": "50 mm gap"},
        {"name": "washdown", "value": True, "quote": "washdown"},
        {"name": "supply_v", "value": 24, "quote": "24 VDC"},
        {"name": "output", "value": "pnp", "quote": "PNP"},
        {"name": "connector", "value": "m12", "quote": "M12"},
        {"name": "ambient_max_c", "value": 70, "quote": "70 °C"},      # not in the text: must be dropped
    ]
    llm = FakeLLM([LLMResponse(text=json.dumps({"fields": fields}), usage=Usage(200, 120), model="fake-1")])
    client, who = make_client(plants.router, storerooms_v3.router, selection.router)
    who.current = principal(scopes=ALL_SCOPES | {"ai:use"})
    client.app.dependency_overrides[selection.get_selection_llm] = lambda: llm
    yield client, db, fake, llm
    client.app.dependency_overrides.clear()


def add_sensor(db, machine_id, catalog, vendor):
    """A sensor recorded on the machine (as a walkdown or an import would)."""
    import store
    from parser import Device, normalize_catalog_number
    from v3_harness import FakeSession, principal

    p = principal()
    base, series = normalize_catalog_number(catalog)
    d = Device(name=f"PE_{catalog}", catalog_number=base, series=series, raw_catalog_number=catalog, vendor=vendor,
               firmware=None, parent=None, slot=None, address=None, keying=None)
    store.devices.upsert_from_ingest(FakeSession(p.tenant_id, p.user_id), machine_id, None, [d])


def test_select_a_sensor_end_to_end(flow):
    c, db, fake, llm = flow
    pid = c.post("/plants", json={"name": "Bottling plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 3"}).json()["id"]
    import store
    from v3_harness import FakeSession, principal
    p = principal()
    s = FakeSession(p.tenant_id, p.user_id)
    filler = db.insert(s, "machine", line_id=lid, name="Filler 2", criticality=4, downtime_cost_per_hour=None)
    capper = db.insert(s, "machine", line_id=lid, name="Capper 1", criticality=3, downtime_cost_per_hour=None)
    add_sensor(db, filler.id, "SYN-WLG16-C69", "SICK AG")
    add_sensor(db, capper.id, "SYN-PZ-CLRW", "Keyence Corporation")
    fake.confirm_lifecycle("Keyence Corporation", "SYN-PZ-CLRW", "discontinued", NOTICE)
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main stores"}).json()["id"]
    assert c.put(f"/storerooms/{sid}/items", files={"file": ("stock.csv", STOCK)}).status_code == 200

    # 1. Free text -> proposed requirement, every field quoted; the made-up field is dropped.
    r = c.post("/selection/requirement", json={"text": NEED})
    assert r.status_code == 200, r.text
    prop = r.json()
    assert prop["ai_status"] == "used" and "needs review" in prop["label"]
    assert [d["name"] for d in prop["dropped"]] == ["ambient_max_c"]
    assert all(f["quote"].lower() in NEED.lower() for f in prop["fields"])
    req = prop["requirement"]
    assert req["supply_type"] == "DC"                     # the keyword reader filled what the AI left out
    assert "colour" not in json.dumps(llm.calls[0]["system"])

    # 2. The engineer confirms, adding an IP rating by hand.
    req["ip_rating"] = "IP69K"

    # 3. Fixed rules match it for this plant.
    r = c.post("/selection/match", json={"requirement": req, "plant_id": pid})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["policy_version"] == "selection-1.0.0" and b["synthetic_catalog"] is True
    assert b["effective"]["max_response_ms"] == 12.5
    best = [x["catalog_number"] for x in b["best"]]
    assert len(best) == 3
    assert best[:2] == ["SYN-WLG16-C69", "SYN-O5G-CLR"]          # on another machine / on the shelf
    top, shelf = b["best"][0], b["best"][1]
    assert top["installed_on"] == ["Filler 2"] and top["manufacturer"] == "SICK AG"
    assert shelf["on_shelf_qty"] == 2 and shelf["shelf_locations"] == ["Main stores"]
    assert b["on_shelf"] == ["SYN-O5G-CLR"]
    for cand in b["best"]:
        assert cand["meets_spec"] and cand["lifecycle_status"] in ("Active", "Active Mature")
        assert all(ch["source"] for ch in cand["checks"])

    # The Keyence sensor meets the spec on paper, but this plant's confirmed record says Discontinued.
    excluded = {e["catalog_number"]: e for e in b["excluded"]}
    pz = excluded["SYN-PZ-CLRW"]
    assert pz["lifecycle_from"] == "plant record"
    assert [f["field"] for f in pz["failed"]] == ["lifecycle"] and pz["failed"][0]["source"] == NOTICE

    # NPN stock on the shelf does not count: it fails the output line, and says so.
    npn = excluded["SYN-E3Z-CLR"]
    assert npn["on_shelf_qty"] == 6 and [f["field"] for f in npn["failed"]] == ["output"]

    assert "compatible" not in r.text.lower() and "safe to install" not in r.text.lower()
