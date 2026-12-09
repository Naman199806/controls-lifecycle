"""Brief 132 item 1: list a plant's storerooms; coverage works with none, one or all of them."""
from types import SimpleNamespace

import pytest
import store
from parser import Device, StoreroomItem

from api.routes import machines as machines_routes
from api.routes import plants as plants_routes
from api.routes import storerooms_v3
from v3_harness import TENANT_B, USER_A, USER_B, TENANT_A, FakeSession, Storeroom, install_fake_store, make_client, principal

MISSING = "00000000-0000-0000-0000-000000000000"


class StoreroomWithListing(Storeroom):
    def list_for_plant(self, s, plant_id, cursor=None, limit=None):
        return self.db.page(self.db.visible(s, "storeroom", plant_id=plant_id), cursor, limit)


def _dev(name, cat):
    return Device(name=name, catalog_number=cat, series=None, raw_catalog_number=cat, vendor="Rockwell Automation",
                  firmware=None, parent=None, slot=None, address=None, keying=None)


def _item(cat, qty=2):
    return StoreroomItem(catalog_number=cat, raw_catalog_number=cat, series=None, description=None,
                         manufacturer=None, qty_on_hand=qty, bin_location="A1", min_qty=None, unit_cost=None)


def _s(tenant=TENANT_A):
    return FakeSession(tenant_id=tenant, user_id=USER_A)


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "storeroom", StoreroomWithListing(db))
    client, who = make_client(plants_routes.router, storerooms_v3.router, machines_routes.router)
    pid = client.post("/plants", json={"name": "P"}).json()["id"]
    lid = client.post(f"/plants/{pid}/lines", json={"name": "L"}).json()["id"]
    mid = client.post(f"/lines/{lid}/machines", json={"name": "M"}).json()["id"]
    store.devices.upsert_from_ingest(_s(), mid, None, [_dev("A", "1756-L83E"), _dev("B", "1756-IB16")])
    return SimpleNamespace(c=client, who=who, pid=pid, mid=mid)


def test_list_is_empty_when_the_plant_has_no_storeroom(api):
    r = api.c.get(f"/plants/{api.pid}/storerooms")
    assert r.status_code == 200
    assert r.json() == {"items": [], "next_cursor": None}


def test_list_returns_only_this_plants_rooms_and_pages(api):
    c = api.c
    other = c.post("/plants", json={"name": "Q"}).json()["id"]
    a = c.post(f"/plants/{api.pid}/storerooms", json={"name": "Main"}).json()
    c.post(f"/plants/{api.pid}/storerooms", json={"name": "Cage"})
    c.post(f"/plants/{other}/storerooms", json={"name": "Elsewhere"})
    page = c.get(f"/plants/{api.pid}/storerooms", params={"limit": 1}).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    names = {x["name"] for x in c.get(f"/plants/{api.pid}/storerooms").json()["items"]}
    assert names == {"Main", "Cage"} and a["plant_id"] == api.pid


def test_list_404_for_missing_plant_and_other_tenant(api):
    assert api.c.get(f"/plants/{MISSING}/storerooms").status_code == 404
    api.who.current = principal(tenant=TENANT_B, user=USER_B)
    assert api.c.get(f"/plants/{api.pid}/storerooms").status_code == 404


def test_coverage_without_a_storeroom_is_empty_not_an_error(api):
    r = api.c.get(f"/machines/{api.mid}/coverage")
    assert r.status_code == 200 and r.json()["matches"] == []


def test_coverage_without_storeroom_id_uses_every_storeroom_of_the_plant(api):
    c = api.c
    main = c.post(f"/plants/{api.pid}/storerooms", json={"name": "Main"}).json()["id"]
    cage = c.post(f"/plants/{api.pid}/storerooms", json={"name": "Cage"}).json()["id"]
    store.storeroom.replace_items(_s(), main, [_item("1756-L83E", 2)])
    store.storeroom.replace_items(_s(), cage, [_item("1756-IB16", 1)])
    by = {m["device_name"]: m for m in c.get(f"/machines/{api.mid}/coverage").json()["matches"]}
    assert by["A"]["match_type"] == "exact" and by["B"]["match_type"] == "exact"
    # naming one storeroom still narrows it
    only = {m["device_name"]: m for m in c.get(f"/machines/{api.mid}/coverage", params={"storeroom_id": main}).json()["matches"]}
    assert only["A"]["match_type"] == "exact" and only["B"]["match_type"] == "no_spare"
