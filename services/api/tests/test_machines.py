from types import SimpleNamespace

import pytest
from parser import Device, StoreroomItem

from api.routes import machines as machines_routes
from api.routes import plants as plants_routes
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

MISSING = "00000000-0000-0000-0000-000000000000"


def dev(name, cat="1756-L83E", series="B"):
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=cat,
                  vendor="Rockwell Automation", firmware=None, parent=None, slot=None,
                  address=None, keying=None)


def item(cat="1756-L83E", series="B", qty=2, bin_="A1"):
    return StoreroomItem(catalog_number=cat, raw_catalog_number=cat, series=series, description=None,
                         manufacturer=None, qty_on_hand=qty, bin_location=bin_, min_qty=None, unit_cost=None)


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    client, who = make_client(plants_routes.router, machines_routes.router)
    pid = client.post("/plants", json={"name": "P"}).json()["id"]
    lid = client.post(f"/plants/{pid}/lines", json={"name": "L"}).json()["id"]
    return SimpleNamespace(client=client, who=who, db=db, pid=pid, lid=lid)


def _session(t=None):
    from v3_harness import TENANT_A, USER_A, FakeSession
    return FakeSession(tenant_id=t or TENANT_A, user_id=USER_A)


def test_create_list_get_machine(api):
    c = api.client
    r = c.post(f"/lines/{api.lid}/machines", json={"name": "Press 1", "criticality": 3,
                                                    "downtime_cost_per_hour": 1200.5})
    assert r.status_code == 201
    m = r.json()
    assert m["line_id"] == api.lid and m["criticality"] == 3
    assert c.get(f"/machines/{m['id']}").json()["name"] == "Press 1"
    assert [x["id"] for x in c.get(f"/lines/{api.lid}/machines").json()["items"]] == [m["id"]]


def test_machine_validation_and_404(api):
    c = api.client
    assert c.post(f"/lines/{api.lid}/machines", json={"name": ""}).status_code == 422
    assert c.post(f"/lines/{api.lid}/machines", json={"name": "M", "criticality": 9}).status_code == 422
    assert c.post(f"/lines/{MISSING}/machines", json={"name": "M"}).status_code == 404
    assert c.get(f"/machines/{MISSING}").status_code == 404
    assert c.get(f"/devices/{MISSING}").status_code == 404


def test_devices_of_machine(api):
    import store
    c = api.client
    mid = c.post(f"/lines/{api.lid}/machines", json={"name": "M"}).json()["id"]
    rows = store.devices.upsert_from_ingest(_session(), mid, None, [dev("PLC1"), dev("IO1", "1756-IB16", "C")])
    page = c.get(f"/machines/{mid}/devices", params={"limit": 1}).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    d = c.get(f"/devices/{rows[1].id}").json()
    assert d["machine_id"] == mid and d["device"]["catalog_number"] == "1756-IB16"


def test_coverage_against_plant_storerooms(api):
    import store
    c = api.client
    mid = c.post(f"/lines/{api.lid}/machines", json={"name": "M"}).json()["id"]
    store.devices.upsert_from_ingest(_session(), mid, None, [dev("PLC1"), dev("IO1", "1756-IB16", "C")])
    room = store.storeroom.create(_session(), "Main", plant_id=api.pid)
    store.storeroom.replace_items(_session(), room.id, [item()])
    r = c.get(f"/machines/{mid}/coverage", params={"storeroom_id": str(room.id)})
    assert r.status_code == 200
    by_name = {m["device_name"]: m for m in r.json()["matches"]}
    assert by_name["PLC1"]["match_type"] == "exact" and by_name["PLC1"]["qty_available"] == 2
    assert by_name["IO1"]["match_type"] == "no_spare"


def test_coverage_rejects_storeroom_of_other_plant(api):
    import store
    c = api.client
    mid = c.post(f"/lines/{api.lid}/machines", json={"name": "M"}).json()["id"]
    other = c.post("/plants", json={"name": "Q"}).json()["id"]
    room = store.storeroom.create(_session(), "Elsewhere", plant_id=other)
    assert c.get(f"/machines/{mid}/coverage", params={"storeroom_id": str(room.id)}).status_code == 404
    assert c.get(f"/machines/{mid}/coverage", params={"storeroom_id": "not-a-uuid"}).status_code == 422


def test_machine_tenant_isolation(api):
    c = api.client
    mid = c.post(f"/lines/{api.lid}/machines", json={"name": "M"}).json()["id"]
    api.who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/machines/{mid}").status_code == 404
    assert c.get(f"/machines/{mid}/devices").status_code == 404
    assert c.post(f"/lines/{api.lid}/machines", json={"name": "X"}).status_code == 404


# ---- brief 70: category / oem / model --------------------------------------------------------------

def test_machine_carries_category_oem_model(api):
    c = api.client
    r = c.post(f"/lines/{api.lid}/machines", json={"name": "Main air compressor", "category": "Compressor",
                                                    "oem": " Atlas Copco ", "model": "GA37"})
    assert r.status_code == 201, r.text
    m = r.json()
    assert (m["category"], m["oem"], m["model"]) == ("compressor", "Atlas Copco", "GA37")
    assert c.get(f"/machines/{m['id']}").json()["model"] == "GA37"
    listed = c.get(f"/lines/{api.lid}/machines").json()["items"]
    assert [(x["category"], x["oem"]) for x in listed] == [("compressor", "Atlas Copco")]
    plain = c.post(f"/lines/{api.lid}/machines", json={"name": "Cell"}).json()
    assert (plain["category"], plain["oem"], plain["model"]) == ("other", None, None)


def test_unknown_category_is_422(api):
    r = api.client.post(f"/lines/{api.lid}/machines", json={"name": "X", "category": "spaceship"})
    assert r.status_code == 422 and "category" in r.text
    assert api.client.post(f"/lines/{api.lid}/machines", json={"name": "X", "model": "m" * 201}).status_code == 422


def test_patch_changes_only_sent_fields(api):
    c = api.client
    mid = c.post(f"/lines/{api.lid}/machines", json={"name": "CNC", "criticality": 3,
                                                      "downtime_cost_per_hour": 900}).json()["id"]
    r = c.patch(f"/machines/{mid}", json={"category": "cnc_machine", "oem": "Haas Automation", "model": "VF-2"})
    assert r.status_code == 200, r.text
    m = r.json()
    assert (m["name"], m["criticality"], m["downtime_cost_per_hour"]) == ("CNC", 3, 900)
    assert (m["category"], m["oem"], m["model"]) == ("cnc_machine", "Haas Automation", "VF-2")
    m2 = c.patch(f"/machines/{mid}", json={"model": None, "criticality": 4}).json()
    assert (m2["model"], m2["oem"], m2["criticality"]) == (None, "Haas Automation", 4)
    assert c.get(f"/machines/{mid}").json() == m2


@pytest.mark.parametrize("body", [{"category": "spaceship"}, {"name": None}, {"category": None}, {"name": ""},
                                  {"criticality": 0}])
def test_patch_validation(api, body):
    mid = api.client.post(f"/lines/{api.lid}/machines", json={"name": "M"}).json()["id"]
    assert api.client.patch(f"/machines/{mid}", json=body).status_code == 422


def test_patch_missing_or_other_tenant_is_404(api):
    c = api.client
    assert c.patch(f"/machines/{MISSING}", json={"oem": "X"}).status_code == 404
    mid = c.post(f"/lines/{api.lid}/machines", json={"name": "M"}).json()["id"]
    api.who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.patch(f"/machines/{mid}", json={"oem": "X"}).status_code == 404
