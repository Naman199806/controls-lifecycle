"""E2E (brief 132): a new plant has no storeroom yet -> listing storerooms and machine coverage still answer (empty,
not an error) -> a storeroom is added and its spares show up in coverage -> a pilot starts as "proposed" and its
clock only begins when it is activated after IT sign-off.

In-memory store stand-ins (services/api/tests); no network, no LLM.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


@pytest.fixture
def env(monkeypatch):
    import store

    from api.routes import machines, plans, plants, storerooms_v3
    from plans_fake import FakePlans
    from v3_harness import Storeroom, install_fake_store, make_client, principal

    class WithListing(Storeroom):
        def list_for_plant(self, s, plant_id, cursor=None, limit=None):
            return self.db.page(self.db.visible(s, "storeroom", plant_id=plant_id), cursor, limit)

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "storeroom", WithListing(db))
    monkeypatch.setattr(store, "plans", FakePlans(db), raising=False)
    c, who = make_client(plants.router, storerooms_v3.router, machines.router, plans.router)
    c.app.dependency_overrides[plans.get_plans_today] = lambda: date(2026, 12, 8)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "inventory:write"}))
    return c


def test_new_plant_without_storeroom_then_with_one_and_a_pilot_waiting_for_it(env):
    import store
    from parser import Device
    from v3_harness import TENANT_A, USER_A, FakeSession

    c = env
    pid = c.post("/plants", json={"name": "Plant North"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 3"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Filler"}).json()["id"]
    dev = Device(name="PLC1", catalog_number="1756-L83E", series=None, raw_catalog_number="1756-L83E",
                 vendor="Rockwell Automation", firmware=None, parent=None, slot=None, address=None, keying=None)
    store.devices.upsert_from_ingest(FakeSession(TENANT_A, USER_A), mid, None, [dev])

    # no storeroom yet: both answer, neither errors
    assert c.get(f"/plants/{pid}/storerooms").json() == {"items": [], "next_cursor": None}
    assert c.get(f"/machines/{mid}/coverage").json() == {"matches": []}

    # a storeroom with one row: coverage now finds the spare without naming the storeroom
    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main"}).json()["id"]
    r = c.put(f"/storerooms/{sid}/items", files={"file": ("s.csv", b"catalog_number,qty_on_hand\n1756-L83E,2\n", "text/csv")})
    assert r.status_code == 200 and r.json()["items_written"] == 1
    assert [x["name"] for x in c.get(f"/plants/{pid}/storerooms").json()["items"]] == ["Main"]
    m = c.get(f"/machines/{mid}/coverage").json()["matches"]
    assert [(x["device_name"], x["match_type"], x["qty_available"]) for x in m] == [("PLC1", "exact", 2)]

    # a pilot starts as proposed; activating it (IT signed off) is a separate, explicit step
    plan = c.post(f"/plants/{pid}/pilot", json={"line_id": lid, "start_date": "2027-01-04",
                  "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "mttr_repeat_faults"}]}).json()
    assert plan["plan"]["status"] == "proposed"
    active = c.post(f"/plans/{plan['plan']['id']}/status", json={"status": "active"})
    assert active.json()["plan"]["status"] == "active"
