"""Coverage for api.routes.search_index (palette bulk read, part card, docs). No Postgres: fake store."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
import store
from parser import Device

from api.routes import search_index as routes
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _device() -> Device:
    return Device(name="CPU", catalog_number="1756-L61", series="B", raw_catalog_number="1756-L61/B",
                  vendor="Rockwell Automation", firmware=None, parent=None, slot=0, address=None, keying=None)


def _machines_for_lines(s, line_ids, cap):
    return [m for ln in line_ids for m in store.machines.list(s, ln).items][:cap]


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    c, who = make_client(routes.router)
    return db, c, who


def who_tenant():
    from v3_harness import TENANT_A
    return TENANT_A


def test_take_follows_cursor_and_caps():
    pages = {None: store.Page(items=[1, 2], next_cursor="x"), "x": store.Page(items=[3, 4], next_cursor=None)}
    assert routes._take(lambda c: pages[c], 10) == [1, 2, 3, 4]
    assert routes._take(lambda c: pages[c], 3) == [1, 2, 3]


def test_search_index_collects_everything_and_hides_other_tenants(env, monkeypatch):
    db, c, who = env
    s = NS(tenant_id=who_tenant(), user_id="u")
    plant = store.plants.create(s, "Plant 1")
    line = store.lines.create(s, plant.id, "Line 1")
    m = store.machines.create(s, line.id, "Press")
    mid = m.id
    dev = NS(id=uuid4(), machine_id=mid, device=_device())
    alarm = NS(id=uuid4(), alarm_number="1", alarm_text="Stop", fault_code="F1", tag=None, bit=None, trigger="t",
               trigger_value=None, severity=1, source_file="a.csv", source_format="csv", source_row=2,
               status="confirmed", confirmed_at=None)
    wo = NS(id=uuid4(), external_id="W1", opened_at=NOW, closed_at=None, asset_ref=None, part_ref=None,
            raw_part_ref=None, description="d", failure_code=None, downtime_minutes=None, type="corrective",
            is_failure=True, machine_id=mid, device_id=None, match_status="matched", match_method=None,
            match_reason=None, source_file=None, source_format=None, source_row=None)
    fc = NS(id=uuid4(), code="E1", meaning="m", causes=["c"], remedy="r", source_document_id=None,
            document_filename="man.pdf", page=3, line=None, quote="q", origin="rule", machine_id=mid)
    monkeypatch.setattr(store, "search_index", NS(
        machines_for_lines=_machines_for_lines, faults_for_machines=lambda s, ids: {mid: [fc]},
        devices_for_machines=lambda s, ids: [dev], alarms_for_machines=lambda s, ids: {mid: [alarm]},
        open_orders_for_machines=lambda s, ids: [wo]))

    body = c.get("/search/index").json()
    assert [p["name"] for p in body["plants"]] == ["Plant 1"]
    assert len(body["lines"]) == 1 and len(body["machines"]) == 1
    assert body["devices"][0]["device"]["catalog_number"] == "1756-L61"
    assert body["faults"][0]["items"][0]["code"] == "E1"
    assert body["alarms"][0]["items"][0]["fault_code"] == "F1"
    assert body["work_orders"][0]["external_id"] == "W1"

    who.current = principal(tenant=TENANT_B, user=USER_B)
    other = c.get("/search/index").json()
    assert other["plants"] == [] and other["lines"] == [] and other["machines"] == []


def test_search_index_caps_lines_and_machines(env, monkeypatch):
    db, c, who = env
    s = NS(tenant_id=who_tenant(), user_id="u")
    monkeypatch.setattr(routes, "CAP_LINES", 1)
    monkeypatch.setattr(routes, "CAP_MACHINES", 1)
    for n in range(2):
        p = store.plants.create(s, f"P{n}")
        for k in range(2):
            ln = store.lines.create(s, p.id, f"L{n}{k}")
            store.machines.create(s, ln.id, f"M{n}{k}")
    monkeypatch.setattr(store, "search_index", NS(
        machines_for_lines=_machines_for_lines, faults_for_machines=lambda s, ids: {},
        devices_for_machines=lambda s, ids: [], alarms_for_machines=lambda s, ids: {},
        open_orders_for_machines=lambda s, ids: []))
    body = c.get("/search/index").json()
    assert len(body["lines"]) == 1 and len(body["machines"]) == 1 and body["faults"] == []


def test_plant_devices_paged(env, monkeypatch):
    db, c, who = env
    dev = NS(id=uuid4(), machine_id=uuid4(), device=_device())
    seen = {}

    def plant_devices(s, pid, cursor=None, limit=None):
        seen.update(pid=str(pid), cursor=cursor, limit=limit)
        return store.Page(items=[dev], next_cursor="n")

    monkeypatch.setattr(store, "search_index", NS(plant_devices=plant_devices))
    pid = uuid4()
    r = c.get(f"/plants/{pid}/devices", params={"cursor": "k", "limit": 5})
    assert r.status_code == 200 and r.json()["next_cursor"] == "n" and len(r.json()["items"]) == 1
    assert seen == {"pid": str(pid), "cursor": "k", "limit": 5}
    assert c.get(f"/plants/{pid}/devices", params={"limit": 0}).status_code == 422
    assert c.get(f"/plants/{pid}/devices", params={"limit": 501}).status_code == 422
    assert c.get("/plants/not-a-uuid/devices").status_code == 422


def test_search_docs_builds_every_kind(env, monkeypatch):
    db, c, who = env
    pid = uuid4()
    long = "x" * 300
    docs = NS(
        sops=lambda s: [dict(id=uuid4(), title="Lube", line_id=uuid4(), line="L1", status="live", plant_id=pid)],
        tickets=lambda s: [dict(id=uuid4(), title="Jam", number=7, machine="Press", status="open", fault_code="F9",
                                plant_id=pid),
                           dict(id=uuid4(), title="Plain", number=8, machine=None, status=None, fault_code=None,
                                plant_id=pid)],
        book_text=lambda s: [dict(page="Pg", section="Sec", page_id=uuid4(), text=long, plant_id=pid),
                             dict(page="Pg2", section="Sec2", page_id=uuid4(), text="", plant_id=pid)],
        people=lambda s, seen: [dict(id=uuid4(), name="Ann", role="Tech", plant_id=pid),
                                dict(id=uuid4(), name="Bob", role="Lead", plant_id=None)])
    import store.search_docs  # noqa: F401
    monkeypatch.setattr(store, "search_docs", docs)
    monkeypatch.setattr(store, "access", NS(facts=lambda s: NS(visible_people=None)))
    items = c.get("/search/docs").json()["items"]
    kinds = [i["kind"] for i in items]
    assert kinds == ["sop", "ticket", "ticket", "book", "book", "person", "person"]
    assert items[1]["sublabel"] == "#7 · Press · open" and items[1]["keywords"] == ["7", "F9"]
    assert items[2]["keywords"] == ["8"]
    assert items[3]["sublabel"].endswith("…") and len(items[3]["sublabel"]) == 120
    assert items[4]["sublabel"] == "Line book" and items[4]["keywords"] == []
    assert items[6]["plant_id"] is None


def test_search_part_card_and_validation(env, monkeypatch):
    db, c, who = env
    mid, pid = uuid4(), uuid4()
    card = dict(catalog_number="1756-L61", series="B",
                stock=[dict(plant_id=pid, plant="P", on_hand=2, min_qty=1, bin="A1")],
                used=[dict(machine_id=mid, machine="Press", line="L1", plant_id=pid, qty=1, critical=True)],
                alternates=[dict(catalog_number="1756-L62", series=None, kind="successor", source_url="https://x.test")])
    import store.search_docs  # noqa: F401
    monkeypatch.setattr(store, "search_docs", NS(part_card=lambda s, cat: card))
    r = c.get("/search/part", params={"catalog_number": "1756-L61"})
    assert r.status_code == 200
    b = r.json()
    assert b["stock"][0]["plant_id"] == str(pid) and b["used"][0]["machine_id"] == str(mid)
    assert b["alternates"][0]["source_url"] == "https://x.test"
    assert c.get("/search/part", params={"catalog_number": "x"}).status_code == 422
    assert c.get("/search/part").status_code == 422
