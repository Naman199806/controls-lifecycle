"""POST /parts/availability over the in-memory store stand-ins (v3_harness + availability_fake).

The router is mounted on a local app; wiring it into api.main is an integration note for the lead.
The real query (store.availability.for_catalog_numbers) has its own DB tests.
"""
from __future__ import annotations

import inspect
import uuid
from datetime import date

import pytest

from alerts_fake import FakeAlerts
from api.routes import availability as routes
from availability_fake import install_fake_availability
from parser import StoreroomItem, normalize_catalog_number
from v3_harness import TENANT_B, USER_B, FakeSession, install_fake_store, make_client, principal

SRC = "https://vendor.example/lifecycle/1756-IB16"
URL = "/parts/availability"


def item(raw, qty, bin_=None, min_qty=None, mfr="Rockwell Automation"):
    base, series = normalize_catalog_number(raw)
    return StoreroomItem(catalog_number=base, raw_catalog_number=raw, series=series, description=None,
                         manufacturer=mfr, qty_on_hand=qty, bin_location=bin_, min_qty=min_qty, unit_cost=None)


class Dev:
    def __init__(self, name, raw, vendor="Rockwell Automation"):
        self.name, self.raw_catalog_number, self.vendor = name, raw, vendor
        self.catalog_number, self.series = normalize_catalog_number(raw)


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    alerts = FakeAlerts(db)
    fake = install_fake_availability(monkeypatch, db, alerts)
    client, who = make_client(routes.router)
    return client, who, db, alerts, fake


def seed(db, tenant=None):
    import store
    p = principal() if tenant is None else principal(tenant=tenant, user=USER_B)
    s = FakeSession(tenant_id=p.tenant_id, user_id=p.user_id)
    p1 = store.plants.create(s, "Plant 1")
    p2 = store.plants.create(s, "Akron plant")
    m1 = store.machines.create(s, store.lines.create(s, p1.id, "Line 1").id, "Press 1")
    m2 = store.machines.create(s, store.lines.create(s, p2.id, "Line 9").id, "Capper 9")
    store.devices.upsert_from_ingest(s, m1.id, None, [Dev("Slot 1", "1756-IB16/A"), Dev("Slot 2", "1756-IB16/A")])
    store.devices.upsert_from_ingest(s, m2.id, None, [Dev("Slot 4", "1756-IB16/A")])
    a = store.storeroom.create(s, "Storeroom A", plant_id=p1.id)
    store.storeroom.replace_items(s, a.id, [item("1756-IB16/A", 3, "12", min_qty=2), item("1756-IB16/B", 4, "14")])
    akron = store.storeroom.create(s, "Akron stores", plant_id=p2.id)
    store.storeroom.replace_items(s, akron.id, [item("1756-IB16/A", 2, "4")])
    loose = store.storeroom.create(s, "Overflow cage")
    store.storeroom.replace_items(s, loose.id, [item("1756-L61/B", 0, "1")])
    return p1, p2, m1, m2


def test_per_part_stock_installed_lifecycle_for_one_plant(api):
    client, _, db, alerts, _ = api
    p1, p2, m1, m2 = seed(db)
    alerts.confirm_lifecycle("Rockwell Automation", "1756-IB16/A", "end_of_life", SRC, date(2026, 12, 1))
    r = client.post(URL, json={"catalog_numbers": ["1756-IB16/A"], "plant_id": str(p1.id)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plant_id"] == str(p1.id) and body["plant_name"] == "Plant 1"
    [part] = body["items"]
    assert part["catalog_number"] == "1756-IB16/A" and part["base_catalog_number"] == "1756-IB16"
    assert part["on_shelf_total"] == 3
    [loc] = part["on_shelf"]
    assert (loc["storeroom_name"], loc["bin"], loc["quantity"], loc["plant_name"]) == ("Storeroom A", "12", 3, "Plant 1")
    assert part["summary"] == "3 in Storeroom A (bin 12)"
    assert part["other_plants"] == [{"plant_id": str(p2.id), "plant_name": "Akron plant", "quantity": 2,
                                     "storerooms": ["Akron stores"]}]
    assert part["other_plants_summary"] == "2 at Akron plant"
    assert part["other_series_on_shelf"] == 4                   # series B: shown, never counted
    assert [(i["machine_name"], i["count"]) for i in part["installed_on"]] == [("Press 1", 2), ("Capper 9", 1)]
    assert part["installed_total"] == 3
    assert len(part["installed_on"][0]["device_ids"]) == 2
    lc = part["lifecycle"]
    assert lc["status"] == "end_of_life" and lc["label"] == "End of Life" and lc["source_url"] == SRC
    assert part["spare_policy"] == {"min_qty": 2, "max_qty": None, "source": "Storeroom min qty (storeroom import)"}


def test_zero_stock_is_explicit_with_lead_time(api):
    client, _, db, _, _ = api
    p1, *_ = seed(db)
    r = client.post(URL, json={"catalog_numbers": ["SYN-WLG16-C69", "1756-L61/B", "9999-NONE"],
                               "plant_id": str(p1.id)})
    syn, l61, none = r.json()["items"]
    assert syn["on_shelf_total"] == 0 and syn["on_shelf"] == []
    assert syn["lead_time"]["days"] == 10 and syn["lead_time"]["source"].startswith("https://datasheets.example/")
    assert syn["summary"] == "None in stock: 10-day lead time"
    assert l61["summary"] == "None in stock: lead time not known"
    assert l61["other_plants"] == []        # the 0 in the unassigned storeroom is not "stock elsewhere"
    assert none["lifecycle"] == {"status": "unknown", "label": "Unknown", "source_url": None, "checked_on": None,
                                 "last_time_buy": None, "manufacturer": None}
    assert none["installed_on"] == [] and none["spare_policy"] is None


def test_without_plant_every_storeroom_counts(api):
    client, _, db, _, _ = api
    seed(db)
    [part] = client.post(URL, json={"catalog_numbers": ["1756-IB16/A"]}).json()["items"]
    assert part["on_shelf_total"] == 5 and part["other_plants"] == [] and part["other_plants_summary"] is None
    assert part["summary"] == "3 in Storeroom A (bin 12), 2 in Akron stores (bin 4)"


def test_unassigned_storeroom_is_reported_apart(api):
    import store
    client, _, db, _, _ = api
    p1, *_ = seed(db)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    cage = [r for r in db.visible(s, "storeroom") if r.name == "Overflow cage"][0]
    store.storeroom.replace_items(s, cage.id, [item("1756-IB16/A", 1)])
    [part] = client.post(URL, json={"catalog_numbers": ["1756-IB16/A"], "plant_id": str(p1.id)}).json()["items"]
    assert {"plant_id": None, "plant_name": None, "quantity": 1, "storerooms": ["Overflow cage"]} in part["other_plants"]
    assert "1 in Overflow cage (no plant)" in part["other_plants_summary"]


def test_one_batch_call_per_request_and_order_kept(api):
    client, _, db, _, fake = api
    p1, *_ = seed(db)
    r = client.post(URL, json={"catalog_numbers": ["1756-L61/B", "1756-IB16/A", "1756-ib16 / a"],
                               "plant_id": str(p1.id)})
    assert [i["catalog_number"] for i in r.json()["items"]] == ["1756-L61/B", "1756-IB16/A"]
    assert fake.calls == 1


def test_validation(api):
    client, _, db, _, _ = api
    seed(db)
    assert client.post(URL, json={"catalog_numbers": []}).status_code == 422
    assert client.post(URL, json={"catalog_numbers": [f"P-{i}" for i in range(201)]}).status_code == 422
    assert client.post(URL, json={"catalog_numbers": ["x" * 101]}).status_code == 422
    assert client.post(URL, json={"catalog_numbers": ["A"], "extra": 1}).status_code == 422


def test_unknown_or_other_tenant_plant_404(api):
    client, who, db, _, _ = api
    p1, *_ = seed(db)
    assert client.post(URL, json={"catalog_numbers": ["A"], "plant_id": str(uuid.uuid4())}).status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.post(URL, json={"catalog_numbers": ["A"], "plant_id": str(p1.id)}).status_code == 404


def test_other_tenant_sees_none_of_it(api):
    client, who, db, _, _ = api
    seed(db)
    who.current = principal(tenant=TENANT_B, user=USER_B)
    [part] = client.post(URL, json={"catalog_numbers": ["1756-IB16/A"]}).json()["items"]
    assert part["on_shelf_total"] == 0 and part["installed_total"] == 0


def test_never_says_compatible():
    text = inspect.getsource(routes).lower()
    assert "compatible\"" not in text and "safe to install\"" not in text


def test_route_declares_plant_read():
    [route] = routes.router.routes
    [dep] = [d.call for d in route.dependant.dependencies if d.name == "principal"]
    assert inspect.getclosurevars(dep).nonlocals["scope"] == "plant:read"
    assert route.methods == {"POST"} and route.path == URL


def test_summary_pure():
    loc = routes.ShelfLocationOut
    a = loc(storeroom_id=uuid.uuid4(), storeroom_name="Storeroom A", plant_id=None, plant_name=None, bin="12",
            quantity=3, min_qty=None)
    b = loc(storeroom_id=uuid.uuid4(), storeroom_name="B", plant_id=None, plant_name=None, bin=None, quantity=1,
            min_qty=None)
    c = loc(storeroom_id=uuid.uuid4(), storeroom_name="C", plant_id=None, plant_name=None, bin="9", quantity=1,
            min_qty=None)
    assert routes.shelf_summary([a, b, c], None) == "3 in Storeroom A (bin 12), 1 in B, +1 more"
    assert routes.shelf_summary([], routes.LeadTimeOut(days=1, source="s")) == "None in stock: 1-day lead time"
