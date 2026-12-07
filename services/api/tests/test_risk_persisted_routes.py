"""Persisted machine risk (brief 57): POST /machines/{id}/risk/refresh and GET /machines/{id}/risk.

On the in-memory store (v3_harness + risk_fake). The real store is covered by
packages/store/tests/test_risk_scores_db.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from parser import Device, StoreroomItem
from risk_fake import install_fake_risk
from work_orders_fake import FakeWO

from api.routes import risk as risk_routes

from v3_harness import TENANT_B, USER_B, FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)
SRC = "https://vendor.example/lifecycle/1756-L61"


def dev(name, cat, series="A", vendor="Rockwell Automation", **kw):
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=f"{cat}/{series}" if series else cat,
                  vendor=vendor, firmware=None, parent="Local", slot=kw.pop("slot", 1), address=None, keying=None, **kw)


def item(cat, qty, series="A"):
    return StoreroomItem(catalog_number=cat, raw_catalog_number=f"{cat}/{series}", series=series, description=None,
                         manufacturer="Rockwell Automation", qty_on_hand=qty, bin_location=None, min_qty=None,
                         unit_cost=None)


def wo(dev_row, machine_id, days_ago, minutes, typ="corrective", row=2, ext=None, tenant=TENANT_A):
    return FakeWO(id=uuid4(), tenant=tenant, external_id=ext or f"WO-{uuid4().hex[:6]}",
                  opened_at=AS_OF - timedelta(days=days_ago), closed_at=None, asset_ref=None, part_ref=None,
                  raw_part_ref=None, description="fault", failure_code=None, downtime_minutes=minutes, type=typ,
                  machine_id=machine_id, device_id=dev_row.id, match_status="matched", match_method="asset",
                  match_reason=None, source_file="maximo.csv", source_format="maximo", source_row=row,
                  import_id=uuid4())


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    fakes = install_fake_risk(monkeypatch, db)
    client, who = make_client(risk_routes.router)
    client.app.dependency_overrides[risk_routes.get_risk_clock] = lambda: (lambda: AS_OF)
    return client, who, db, fakes


def seed(db, fakes, tenant=TENANT_A, user=USER_A, storeroom=True):
    import store
    s = FakeSession(tenant, user)
    p = store.plants.create(s, "Akron")
    ln = store.lines.create(s, p.id, "Filler line 1")
    m = store.machines.create(s, ln.id, "Filler PLC cell", criticality=4, downtime_cost_per_hour=None)
    rows = {r.device.name: r for r in store.devices.upsert_from_ingest(s, m.id, None, [
        dev("Local", "1756-L61", series=None, slot=0, is_controller=True),
        dev("DI_Slot2", "1756-IB16"),
        dev("DO_Slot3", "1756-OB16E"),
    ])}
    if storeroom:
        room = store.storeroom.create(s, "Main crib", plant_id=p.id)
        store.storeroom.replace_items(s, room.id, [item("1756-IB16", 3), item("1756-OB16E", 1, series="B")])
    fakes.catalog.record("Rockwell Automation", "1756-L61", None, "discontinued", SRC)
    fakes.catalog.record("Rockwell Automation", "1756-IB16", "A", "active", "https://vendor.example/ib16")
    fakes.work_orders.orders += [
        wo(rows["DO_Slot3"], m.id, 30, 600, row=3, ext="WO-1"),
        wo(rows["DO_Slot3"], m.id, 200, 300, row=5, ext="WO-2"),
        wo(rows["DO_Slot3"], m.id, 100, 900, typ="preventive", row=7, ext="WO-3"),   # not a failure
        wo(rows["DO_Slot3"], m.id, 900, 600, row=9, ext="WO-OLD"),                    # outside 24 months
    ]
    return m, rows


def test_refresh_scores_every_device_with_lifecycle_spares_and_failures(env):
    client, _, db, fakes = env
    m, rows = seed(db, fakes)
    r = client.post(f"/machines/{m.id}/risk/refresh")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["machine_id"] == str(m.id) and body["computed_at"] and body["spares_checked"] is True
    assert body["as_of"].startswith("2026-12-01") and body["failure_window_months"] == 24
    by = {x["device_name"]: x for x in body["scores"]}
    assert set(by) == {"Local", "DI_Slot2", "DO_Slot3"}
    assert [x["score"] for x in body["scores"]] == sorted((x["score"] for x in body["scores"]), reverse=True)

    local = {f["name"]: f for f in by["Local"]["factors"]}
    assert by["Local"]["lifecycle_status"] == "discontinued" and by["Local"]["lifecycle_source_url"] == SRC
    assert local["lifecycle"]["points"] == 45 and local["spares"]["reason"] == "no spare in stock"
    assert by["Local"]["device_id"] == str(rows["Local"].id)

    di = {f["name"]: f for f in by["DI_Slot2"]["factors"]}
    assert by["DI_Slot2"]["lifecycle_status"] == "active" and di["spares"]["reason"] == "3 exact spare(s) in stock"

    do = by["DO_Slot3"]
    f = {x["name"]: x for x in do["factors"]}
    assert do["lifecycle_status"] == "unknown" and do["lifecycle_source_url"] is None   # no record: not guessed
    assert "different series" in f["spares"]["reason"]
    assert do["failures"] == 2 and do["failure_downtime_minutes"] == 900
    assert f["failure_frequency"]["points"] == 5
    assert "maximo.csv row 3 (WO-1)" in f["failure_frequency"]["reason"]
    assert "WO-OLD" not in f["failure_frequency"]["reason"] and "WO-3" not in f["failure_frequency"]["reason"]
    assert f["failure_downtime"]["points"] == 5      # 15 h >= 8 h tier
    assert sum(x["points"] for x in do["factors"]) == do["score"]

    mach = body["machine"]
    assert mach["device_count"] == 3 and mach["max_score"] == body["scores"][0]["score"]
    assert body["weights_version"] == mach["weights_version"] == "risk-1.0.0"


def test_get_returns_latest_saved_scores_with_factors(env):
    client, _, db, fakes = env
    m, _ = seed(db, fakes)
    empty = client.get(f"/machines/{m.id}/risk")
    assert empty.status_code == 200
    assert empty.json()["computed_at"] is None and empty.json()["scores"] == [] and empty.json()["machine"] is None

    first = client.post(f"/machines/{m.id}/risk/refresh").json()
    fakes.catalog.record("Rockwell Automation", "1756-OB16E", None, "end_of_life", "https://vendor.example/ob16e")
    second = client.post(f"/machines/{m.id}/risk/refresh").json()
    got = client.get(f"/machines/{m.id}/risk").json()
    assert got == second and got != first
    do = next(x for x in got["scores"] if x["device_name"] == "DO_Slot3")
    assert do["lifecycle_status"] == "end_of_life" and do["factors"]
    assert len(fakes.risk.rows) == 2 and fakes.risk.rows[-1].score == got["machine"]["max_score"]


def test_same_input_same_scores(env):
    client, _, db, fakes = env
    m, _ = seed(db, fakes)
    a = client.post(f"/machines/{m.id}/risk/refresh").json()
    b = client.post(f"/machines/{m.id}/risk/refresh").json()
    strip = lambda x: {k: v for k, v in x.items() if k != "computed_at"}  # noqa: E731
    assert strip(a) == strip(b)
    assert fakes.risk.rows[0].components == fakes.risk.rows[1].components


def test_no_storeroom_means_spares_not_checked(env):
    client, _, db, fakes = env
    m, _ = seed(db, fakes, storeroom=False)
    body = client.post(f"/machines/{m.id}/risk/refresh").json()
    assert body["spares_checked"] is False and body["storeroom_ids"] == []
    reasons = {next(f["reason"] for f in x["factors"] if f["name"] == "spares") for x in body["scores"]}
    assert reasons == {"no storeroom match supplied; treated as no spare"}


def test_explicit_storeroom_must_be_in_the_machines_plant(env):
    import store
    client, _, db, fakes = env
    m, _ = seed(db, fakes)
    s = FakeSession(TENANT_A, USER_A)
    other = store.storeroom.create(s, "Toledo crib", plant_id=store.plants.create(s, "Toledo").id)
    r = client.post(f"/machines/{m.id}/risk/refresh", json={"storeroom_ids": [str(other.id)]})
    assert r.status_code == 404, r.text
    assert r.json()["error"]["code"]
    own = store.risk_scores.plant_storeroom_ids(s, m.id)
    ok = client.post(f"/machines/{m.id}/risk/refresh", json={"storeroom_ids": [str(own[0])]})
    assert ok.status_code == 200 and ok.json()["storeroom_ids"] == [str(own[0])]


def test_tenant_isolation(env):
    client, who, db, fakes = env
    m, _ = seed(db, fakes)
    assert client.post(f"/machines/{m.id}/risk/refresh").status_code == 200
    who.current = principal(TENANT_B, USER_B)
    assert client.get(f"/machines/{m.id}/risk").status_code == 404
    assert client.post(f"/machines/{m.id}/risk/refresh").status_code == 404
    assert len(fakes.risk.rows) == 1


def test_unknown_machine_is_404(env):
    client, *_ = env
    assert client.get(f"/machines/{uuid4()}/risk").status_code == 404
    assert client.post(f"/machines/{uuid4()}/risk/refresh").status_code == 404


def test_too_many_devices_is_422(env, monkeypatch):
    client, _, db, fakes = env
    m, _ = seed(db, fakes)
    monkeypatch.setattr(risk_routes, "MAX_MACHINE_DEVICES", 2)
    r = client.post(f"/machines/{m.id}/risk/refresh")
    assert r.status_code == 422 and "more than 2 devices" in r.text
    assert fakes.risk.rows == []


@pytest.mark.parametrize("method,path,scope", [
    ("post", f"/machines/{uuid4()}/risk/refresh", "plant:write"),
    ("get", f"/machines/{uuid4()}/risk", "plant:read"),
    ("post", "/risk/devices", "rules:read"),
])
def test_scopes(method, path, scope):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(risk_routes.router)
    others = frozenset({"plant:read", "plant:write", "rules:read"}) - {scope}

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=others)
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    c = TestClient(app, raise_server_exceptions=False)
    kw = {"json": {"items": [{"device": {"name": "A", "catalog_number": "1756-ENBT"}}]}} if path == "/risk/devices" else {}
    r = getattr(c, method)(path, **kw)
    assert r.status_code == 403, (path, r.status_code, r.text)


def test_score_machine_devices_is_pure_and_deterministic():
    from types import SimpleNamespace
    d1 = SimpleNamespace(id=uuid4(), device=dev("B", "1756-IB16"))
    d2 = SimpleNamespace(id=uuid4(), device=dev("A", "1756-IB16"))
    args = dict(criticality=None, downtime_cost_per_hour=None, lifecycle={}, matches=None, history={}, as_of=AS_OF)
    one = risk_routes.score_machine_devices([d1, d2], **args)
    two = risk_routes.score_machine_devices([d2, d1], **args)
    assert one == two
    assert [x.device_name for x in one[0]] == ["A", "B"]      # ties: by name
    with pytest.raises(ValueError):
        risk_routes.score_machine_devices([d1], **{**args, "as_of": datetime(2026, 12, 1)})  # naive clock
