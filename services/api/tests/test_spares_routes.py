"""Spares recommendation routes over the in-memory store stand-ins (v3_harness + a local facts fake).

The router is mounted on a local app; wiring it into api.main is an integration note for the lead.
The real store queries (store.alerts.scan_facts, store.work_orders.history_for_devices) have their
own DB tests.
"""
from __future__ import annotations

import csv
import inspect
import io
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone

import pytest

import store
from api.routes import spares as spares_routes
from store.alerts import DeviceFact, ScanFacts, SpareFact
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

SRC = "https://vendor.example/lifecycle/1756-L61"
NOW = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)


@dataclass(frozen=True)
class DeviceFactLTB(DeviceFact):
    """A DeviceFact that also carries the last-time-buy date (see the route's integration note)."""
    lifecycle_last_time_buy: date | None = None


@dataclass(frozen=True)
class WO:
    source_file: str
    source_row: int
    external_id: str
    opened_at: datetime
    downtime_minutes: int = 30
    type: str = "corrective"

    @property
    def is_failure(self) -> bool:
        return self.type == "corrective"


class FakeFacts:
    """Per-tenant facts, as store.alerts.scan_facts would read them under RLS."""

    def __init__(self):
        self.devices: dict[str, list] = {}
        self.spares: dict[str, list] = {}
        self.orders: dict[str, list] = {}

    def scan_facts(self, s):
        return ScanFacts(devices=tuple(self.devices.get(s.tenant_id, [])),
                         spares=tuple(self.spares.get(s.tenant_id, [])))

    def history_for_devices(self, s, device_ids):
        return {d: list(self.orders.get(str(d), [])) for d in device_ids}


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    facts = FakeFacts()
    monkeypatch.setattr(store, "alerts", facts, raising=False)
    monkeypatch.setattr(store, "work_orders", facts, raising=False)
    monkeypatch.setattr(spares_routes, "_now", lambda: NOW)
    client, who = make_client(spares_routes.router)
    return client, who, db, facts


def plant(client, name="North plant"):
    from store import plants

    from v3_harness import FakeSession
    p = principal()
    return plants.create(FakeSession(tenant_id=p.tenant_id, user_id=p.user_id), name).id


def dev(plant_id, cat, i=0, crit=3, status=None, url=None, ltb=None, machine=None, vendor="Rockwell Automation"):
    from parser import normalize_catalog_number
    base, series = normalize_catalog_number(cat)
    return DeviceFactLTB(
        id=uuid.uuid5(uuid.NAMESPACE_URL, f"{plant_id}/{cat}/{i}"), name=f"{cat}-{i}",
        machine_id=machine or uuid.UUID(int=i + 1), machine_name=f"Machine {i}", plant_id=plant_id,
        criticality=crit, downtime_cost_per_hour=None, raw_catalog_number=cat, catalog_number=base, series=series,
        vendor=vendor, is_controller=False, lifecycle_status=status, lifecycle_source_url=url,
        lifecycle_checked_on=None, lifecycle_last_time_buy=ltb)


def spare(plant_id, cat, qty, room="Main storeroom"):
    from parser import normalize_catalog_number
    base, series = normalize_catalog_number(cat)
    return SpareFact(storeroom_id=uuid.UUID(int=7), storeroom_name=room, plant_id=plant_id,
                     raw_catalog_number=cat, catalog_number=base, series=series,
                     manufacturer="Rockwell Automation", quantity=qty)


def seed(facts, plant_id, tenant=None):
    tenant = tenant or principal().tenant_id
    devs = ([dev(plant_id, "1756-L61/B", i, crit=5, status="discontinued", url=SRC) for i in range(2)]
            + [dev(plant_id, "1756-IB16/A", i, crit=4, status="end_of_life", url=SRC + "/ib16",
                   ltb=date(2027, 3, 1)) for i in range(12)]
            + [dev(plant_id, "1756-EN2T/D", i, crit=2, status="active", url=SRC + "/en2t") for i in range(3)])
    facts.devices.setdefault(tenant, []).extend(devs)
    facts.spares.setdefault(tenant, []).extend([
        spare(plant_id, "1756-EN2T/D", 2), spare(plant_id, "1756-IB16/A", 1), spare(plant_id, "1756-L61/A", 4)])
    return devs


def url(plant_id, suffix=""):
    return f"/plants/{plant_id}/spares/recommendations{suffix}"


def test_recommendations_sorted_with_totals(api):
    client, _, _, facts = api
    pid = plant(client)
    seed(facts, pid)
    r = client.get(url(pid))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plant_id"] == str(pid) and body["plant_name"] == "North plant"
    assert body["policy_version"] == "spares-1.0.0" and body["as_of"] == "2026-12-07"
    cats = [i["catalog_number"] for i in body["items"]]
    assert cats == ["1756-L61/B", "1756-IB16/A", "1756-EN2T/D"]
    l61, ib16, en2t = body["items"]
    assert l61["priority"] == "critical" and l61["on_shelf"] == 0 and l61["mismatch_on_shelf"] == 4
    assert l61["action"] == "Buy remaining stock or plan migration" and l61["migration_device_id"]
    assert ib16["last_time_buy"] == "2027-03-01" and ib16["action"].startswith("Buy ")
    assert en2t["priority"] == "covered" and en2t["shortfall"] == 0
    t = body["totals"]
    assert t["lines"] == 3 and t["installed"] == 17 and t["shortfall"] == l61["shortfall"] + ib16["shortfall"]
    assert all("(source:" in reason for i in body["items"] for reason in i["reasons"])
    assert body["next_cursor"] is None


def test_only_this_plant(api):
    client, _, _, facts = api
    a, b = plant(client, "A"), plant(client, "B")
    seed(facts, a)
    facts.devices[principal().tenant_id].append(dev(b, "1769-L33ER/A"))
    facts.spares[principal().tenant_id].append(spare(b, "1756-L61/B", 9))
    body = client.get(url(a)).json()
    assert "1769-L33ER/A" not in [i["catalog_number"] for i in body["items"]]
    assert body["items"][0]["on_shelf"] == 0  # plant B's shelf does not cover plant A


def test_storeroom_without_plant_is_not_counted(api):
    client, _, _, facts = api
    pid = plant(client)
    seed(facts, pid)
    facts.spares[principal().tenant_id].append(spare(None, "1756-L61/B", 9))
    assert client.get(url(pid)).json()["items"][0]["on_shelf"] == 0


def test_failure_history_feeds_the_rule(api):
    client, _, _, facts = api
    pid = plant(client)
    devs = seed(facts, pid)
    en2t = next(d for d in devs if d.catalog_number == "1756-EN2T")
    facts.orders[str(en2t.id)] = [WO("wo.csv", 2, "WO-1", datetime(2026, 6, 1, tzinfo=timezone.utc)),
                                  WO("wo.csv", 3, "WO-2", datetime(2026, 7, 1, tzinfo=timezone.utc)),
                                  WO("wo.csv", 4, "WO-3", datetime(2020, 1, 1, tzinfo=timezone.utc)),
                                  WO("wo.csv", 5, "WO-4", datetime(2026, 8, 1, tzinfo=timezone.utc), type="preventive")]
    item = next(i for i in client.get(url(pid)).json()["items"] if i["catalog_number"] == "1756-EN2T/D")
    assert item["failures"] == 2
    assert any("wo.csv row 2 (WO-1)" in reason for reason in item["reasons"])


def test_paging_keeps_totals(api):
    client, _, _, facts = api
    pid = plant(client)
    seed(facts, pid)
    first = client.get(url(pid), params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = client.get(url(pid), params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert [i["catalog_number"] for i in second["items"]] == ["1756-EN2T/D"] and second["next_cursor"] is None
    assert first["totals"] == second["totals"]
    assert client.get(url(pid), params={"cursor": "nope"}).status_code == 400


def test_priority_filter(api):
    client, _, _, facts = api
    pid = plant(client)
    seed(facts, pid)
    body = client.get(url(pid), params={"priority": ["low", "covered"]}).json()
    assert [i["priority"] for i in body["items"]] == ["covered"]
    body = client.get(url(pid), params={"priority": "critical"}).json()
    assert [i["catalog_number"] for i in body["items"]] == ["1756-L61/B", "1756-IB16/A"]
    assert body["totals"]["lines"] == 3  # totals are for the whole plant
    assert client.get(url(pid), params={"priority": "urgent"}).status_code == 422


def test_csv_export(api):
    client, _, _, facts = api
    pid = plant(client)
    seed(facts, pid)
    r = client.get(url(pid, ".csv"))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"] and ".csv" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [x["catalog_number"] for x in rows] == ["1756-L61/B", "1756-IB16/A", "1756-EN2T/D"]
    assert rows[0]["priority"] == "critical" and rows[0]["policy_version"] == "spares-1.0.0"
    assert "(source:" in rows[0]["reasons"]
    assert set(rows[0]) >= {"catalog_number", "description", "installed", "on_shelf", "target", "shortfall",
                            "priority", "action", "reasons"}


def test_csv_neutralises_formulas(api):
    client, _, _, facts = api
    pid = plant(client)
    facts.devices[principal().tenant_id] = [dev(pid, "=HYPERLINK(1)", vendor="@evil")]
    rows = list(csv.DictReader(io.StringIO(client.get(url(pid, ".csv")).text)))
    assert rows[0]["catalog_number"].startswith("'=") and rows[0]["vendor"].startswith("'@")


def test_empty_plant(api):
    client, _, _, _ = api
    pid = plant(client)
    body = client.get(url(pid)).json()
    assert body["items"] == [] and body["totals"]["lines"] == 0


def test_unknown_plant_404(api):
    client, _, _, _ = api
    assert client.get(url(uuid.uuid4())).status_code == 404
    assert client.get(url(uuid.uuid4(), ".csv")).status_code == 404


def test_other_tenant_cannot_see_plant(api):
    client, who, _, facts = api
    pid = plant(client)
    seed(facts, pid)
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(url(pid)).status_code == 404


def test_deterministic(api):
    client, _, _, facts = api
    pid = plant(client)
    seed(facts, pid)
    assert client.get(url(pid)).json() == client.get(url(pid)).json()


def test_routes_declare_plant_read():
    seen = set()
    for route in spares_routes.router.routes:
        [dep] = [d.call for d in route.dependant.dependencies if d.name == "principal"]
        assert inspect.getclosurevars(dep).nonlocals["scope"] == "plant:read"
        assert route.methods == {"GET"}
        seen.add(route.path)
    assert seen == {"/plants/{plant_id}/spares/recommendations", "/plants/{plant_id}/spares/recommendations.csv"}
