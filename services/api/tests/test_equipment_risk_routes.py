"""Brief 70: the whole machine gets its own saved risk score next to its parts.

POST /machines/{id}/risk/refresh stores a machine-level score from rules.score_equipment (the model's own
lifecycle when oem + model is an `equipment` catalog part, key spare parts from confirmed manual rows,
failure history, criticality) and GET /machines/{id}/risk returns it with the device scores.
On the in-memory store (v3_harness + risk_fake); the real reads are in packages/store/tests.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from parser import Device, StoreroomItem
from risk_fake import install_fake_risk
from rules import KeyPart, failure_history, score_equipment
from work_orders_fake import FakeWO

from api.routes import risk as risk_routes

from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, FakeSession, install_fake_store, make_client, principal

AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)
GA37_SRC = "https://vendor.example/compressors/ga37/lifecycle"
FILTER_SRC = "https://vendor.example/parts/1613-6105-00"
VALVE_SRC = "https://vendor.example/parts/1622-3600-00"
PLC_SRC = "https://vendor.example/lifecycle/1756-L61"


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    fakes = install_fake_risk(monkeypatch, db)
    client, who = make_client(risk_routes.router)
    client.app.dependency_overrides[risk_routes.get_risk_clock] = lambda: (lambda: AS_OF)
    return SimpleNamespace(client=client, who=who, db=db, fakes=fakes, s=FakeSession(TENANT_A, USER_A))


def item(cat, qty, series=None, maker="Atlas Copco"):
    return StoreroomItem(catalog_number=cat, raw_catalog_number=cat, series=series, description=None,
                         manufacturer=maker, qty_on_hand=qty, bin_location=None, min_qty=None, unit_cost=None)


def wo(machine_id, days_ago, minutes, ext, typ="corrective", row=2, tenant=TENANT_A):
    return FakeWO(id=uuid4(), tenant=tenant, external_id=ext, opened_at=AS_OF - timedelta(days=days_ago),
                  closed_at=None, asset_ref="Main air compressor", part_ref=None, raw_part_ref=None,
                  description="trip", failure_code=None, downtime_minutes=minutes, type=typ, machine_id=machine_id,
                  device_id=None, match_status="matched", match_method="asset", match_reason=None,
                  source_file="cmms.csv", source_format="generic", source_row=row, import_id=uuid4())


def compressor(e, *, model="GA37", oem="Atlas Copco", storeroom=True, status="discontinued"):
    import store
    p = store.plants.create(e.s, "Akron")
    ln = store.lines.create(e.s, p.id, "Utilities")
    m = store.machines.create(e.s, ln.id, "Main air compressor", criticality=5, downtime_cost_per_hour=6000,
                              category="compressor", oem=oem, model=model)
    if status:
        e.fakes.catalog.equipment("Atlas Copco", "GA37", status, GA37_SRC)
    filt = e.fakes.risk.confirm_manual_part(m.id, "Atlas Copco", "1613-6105-00", "Air filter element")
    valve = e.fakes.risk.confirm_manual_part(m.id, "Atlas Copco", "1622-3600-00", "Minimum pressure valve")
    e.fakes.catalog.record("Atlas Copco", "1613-6105-00", None, "discontinued", FILTER_SRC)
    e.fakes.catalog.record("Atlas Copco", "1622-3600-00", None, "active", VALVE_SRC)
    if storeroom:
        room = store.storeroom.create(e.s, "Main crib", plant_id=p.id)
        store.storeroom.replace_items(e.s, room.id, [item("1622-3600-00", 2), item("1613-6105-00", 4, maker="Other")])
    e.fakes.work_orders.orders += [
        wo(m.id, 40, 600, "C-104", row=5),
        wo(m.id, 300, 180, "C-102", row=3),
        wo(m.id, 200, 300, "C-103", typ="preventive", row=4),      # not a failure
        wo(m.id, 1000, 999, "C-OLD", row=6),                        # outside the 24-month window
    ]
    return m, filt, valve


def test_refresh_stores_a_machine_score_with_cited_factors(env):
    m, filt, valve = compressor(env)
    r = env.client.post(f"/machines/{m.id}/risk/refresh")
    assert r.status_code == 200, r.text
    body = r.json()
    eq = body["equipment"]
    assert eq["device_name"] == "Main air compressor" and eq["catalog_number"] == "GA37"
    assert (eq["category"], eq["oem"], eq["model"]) == ("compressor", "Atlas Copco", "GA37")
    assert eq["lifecycle_status"] == "discontinued" and eq["lifecycle_source_url"] == GA37_SRC
    assert eq["catalog_part_id"] == str(env.fakes.catalog.parts[("atlas copco", "GA37", None)])
    f = {x["name"]: x for x in eq["factors"]}
    assert GA37_SRC in f["lifecycle"]["reason"] and f["lifecycle"]["points"] == 45
    # Filter: discontinued, the only stock is another maker's -> none on shelf. Valve: active, 2 on shelf.
    kp = {k["catalog_number"]: k for k in eq["key_parts"]}
    assert kp["1613-6105-00"]["qty_on_shelf"] == 0 and kp["1613-6105-00"]["lifecycle_source_url"] == FILTER_SRC
    assert kp["1622-3600-00"]["qty_on_shelf"] == 2 and kp["1622-3600-00"]["lifecycle_status"] == "active"
    assert kp["1613-6105-00"]["description"] == "Air filter element"
    assert f["key_parts"]["points"] == 10 and FILTER_SRC in f["key_parts"]["reason"]
    assert "1622-3600-00" not in f["key_parts"]["reason"]
    assert eq["failures"] == 2 and eq["failure_downtime_minutes"] == 780
    assert "cmms.csv row 5 (C-104)" in f["failure_frequency"]["reason"]
    assert "C-OLD" not in f["failure_frequency"]["reason"] and "C-103" not in f["failure_frequency"]["reason"]
    assert sum(x["points"] for x in eq["factors"]) == eq["score"]
    # No devices: the parts roll-up is empty and the saved score is the machine's own.
    assert body["scores"] == [] and body["machine"]["device_count"] == 0
    assert env.fakes.risk.rows[-1].score == eq["score"]


def test_machine_score_equals_rules_score_equipment(env):
    m, *_ = compressor(env)
    eq = env.client.post(f"/machines/{m.id}/risk/refresh").json()["equipment"]
    orders = env.fakes.risk.machine_history(env.s, m.id)
    want = score_equipment(
        "Main air compressor", "GA37", "discontinued", lifecycle_source=GA37_SRC,
        key_parts=[KeyPart(catalog_number="1613-6105-00", description="Air filter element",
                           lifecycle_status="discontinued", lifecycle_source=FILTER_SRC, qty_on_shelf=0),
                   KeyPart(catalog_number="1622-3600-00", description="Minimum pressure valve",
                           lifecycle_status="active", lifecycle_source=VALVE_SRC, qty_on_shelf=2)],
        machine_criticality=5, downtime_cost_per_hour=6000.0, failure_history=failure_history(orders, as_of=AS_OF))
    assert eq["score"] == want.score and eq["band"] == want.band
    assert [(x["name"], x["points"], x["reason"]) for x in eq["factors"]] == [
        (x.name, x.points, x.reason) for x in want.factors]


def test_get_returns_machine_score_and_parts(env):
    import store
    m, *_ = compressor(env)
    empty = env.client.get(f"/machines/{m.id}/risk").json()
    assert empty["equipment"] is None and empty["computed_at"] is None
    store.devices.upsert_from_ingest(env.s, m.id, None, [Device(
        name="Controller", catalog_number="1756-L61", series=None, raw_catalog_number="1756-L61",
        vendor="Rockwell Automation", firmware=None, parent=None, slot=0, address=None, keying=None)])
    env.fakes.catalog.record("Rockwell Automation", "1756-L61", None, "discontinued", PLC_SRC)
    posted = env.client.post(f"/machines/{m.id}/risk/refresh").json()
    got = env.client.get(f"/machines/{m.id}/risk").json()
    assert got == posted
    assert got["equipment"]["score"] > 0 and [x["device_name"] for x in got["scores"]] == ["Controller"]
    worst = max(got["equipment"]["score"], got["machine"]["max_score"])
    assert env.fakes.risk.rows[-1].score == worst
    assert env.fakes.risk.rows[-1].components["version"] == 2


def test_model_not_in_catalog_reads_unknown_not_guessed(env):
    m, *_ = compressor(env, model="GA55", status=None)
    eq = env.client.post(f"/machines/{m.id}/risk/refresh").json()["equipment"]
    assert eq["lifecycle_status"] == "unknown" and eq["lifecycle_source_url"] is None and eq["catalog_part_id"] is None
    lc = next(x for x in eq["factors"] if x["name"] == "lifecycle")
    assert lc["reason"] == "machine model lifecycle status not known (no source recorded)"


def test_a_non_equipment_part_with_the_same_number_is_not_used(env):
    m, *_ = compressor(env, status=None)
    env.fakes.catalog.part("Atlas Copco", "GA37", "io")
    env.fakes.catalog.record("Atlas Copco", "GA37", None, "discontinued", "https://vendor.example/not-a-machine")
    eq = env.client.post(f"/machines/{m.id}/risk/refresh").json()["equipment"]
    assert eq["lifecycle_status"] == "unknown" and eq["catalog_part_id"] is None


def test_oem_matched_case_insensitively(env):
    m, *_ = compressor(env, oem="ATLAS COPCO")
    eq = env.client.post(f"/machines/{m.id}/risk/refresh").json()["equipment"]
    assert eq["lifecycle_status"] == "discontinued"


def test_no_storeroom_means_key_parts_have_none_on_shelf(env):
    m, *_ = compressor(env, storeroom=False)
    body = env.client.post(f"/machines/{m.id}/risk/refresh").json()
    assert body["spares_checked"] is False
    assert {k["qty_on_shelf"] for k in body["equipment"]["key_parts"]} == {0}


# ---- PLC modules: unchanged -----------------------------------------------------------------------

def _plc(e, **machine_kw):
    import store
    p = store.plants.create(e.s, "Akron")
    ln = store.lines.create(e.s, p.id, "Filler line 1")
    m = store.machines.create(e.s, ln.id, "Filler PLC cell", criticality=4, downtime_cost_per_hour=None, **machine_kw)
    dev = lambda n, c, ser="A", slot=1, **kw: Device(  # noqa: E731
        name=n, catalog_number=c, series=ser, raw_catalog_number=f"{c}/{ser}" if ser else c,
        vendor="Rockwell Automation", firmware=None, parent="Local", slot=slot, address=None, keying=None, **kw)
    store.devices.upsert_from_ingest(e.s, m.id, None, [
        dev("Local", "1756-L61", ser=None, slot=0, is_controller=True), dev("DI_Slot2", "1756-IB16"),
        dev("DO_Slot3", "1756-OB16E")])
    room = store.storeroom.create(e.s, "Main crib", plant_id=p.id)
    store.storeroom.replace_items(e.s, room.id, [item("1756-IB16", 3, "A", "Rockwell Automation")])
    e.fakes.catalog.record("Rockwell Automation", "1756-L61", None, "discontinued", PLC_SRC)
    e.fakes.catalog.record("Rockwell Automation", "1756-IB16", "A", "active", "https://vendor.example/ib16")
    return m


# Device scores of this PLC cell before brief 70 (risk weights risk-1.1.0). Must not move.
PLC_SCORES = {"Local": 90, "DO_Slot3": 54, "DI_Slot2": 0}


@pytest.mark.parametrize("kw", [{}, {"category": "plc_cell"}])
def test_plc_cell_scores_unchanged_and_no_machine_score(env, kw):
    m = _plc(env, **kw)
    body = env.client.post(f"/machines/{m.id}/risk/refresh").json()
    assert {x["device_name"]: x["score"] for x in body["scores"]} == PLC_SCORES
    assert body["equipment"] is None
    assert env.fakes.risk.rows[-1].score == body["machine"]["max_score"] == max(PLC_SCORES.values())


def test_plc_cell_with_a_model_gets_a_machine_score_but_same_device_scores(env):
    m = _plc(env, category="plc_cell", oem="Krones", model="Modulfill")
    body = env.client.post(f"/machines/{m.id}/risk/refresh").json()
    assert {x["device_name"]: x["score"] for x in body["scores"]} == PLC_SCORES
    assert body["equipment"]["model"] == "Modulfill" and body["equipment"]["lifecycle_status"] == "unknown"


def test_other_tenant_cannot_read_machine_score(env):
    m, *_ = compressor(env)
    assert env.client.post(f"/machines/{m.id}/risk/refresh").status_code == 200
    env.who.current = principal(TENANT_B, USER_B)
    assert env.client.get(f"/machines/{m.id}/risk").status_code == 404
    assert env.client.post(f"/machines/{m.id}/risk/refresh").status_code == 404


def test_shelf_count_matches_base_series_and_maker():
    part = SimpleNamespace(catalog_number="1613-6105-00", series=None, manufacturer="Atlas Copco")
    items = [item("1613-6105-00", 2), item("1613-6105-00", 1, maker=None), item("1613-6105-00", 5, maker="Other"),
             item("1613-6105-01", 9)]
    assert risk_routes.shelf_count(part, items) == 3
    assert risk_routes.shelf_count(part, None) == 0
    b = SimpleNamespace(catalog_number="1756-IB16", series="B", manufacturer=None)
    assert risk_routes.shelf_count(b, [item("1756-IB16", 2, "B"), item("1756-IB16", 4, "A"), item("1756-IB16", 1)]) == 3


@pytest.mark.parametrize("model,category,want", [
    (None, "other", False), (None, "plc_cell", False), ("", "compressor", True), ("GA37", "other", True),
    ("Modulfill", "plc_cell", True), (None, "cnc_machine", True)])
def test_which_machines_get_their_own_score(model, category, want):
    assert risk_routes.has_equipment_score(SimpleNamespace(model=model, category=category)) is want
