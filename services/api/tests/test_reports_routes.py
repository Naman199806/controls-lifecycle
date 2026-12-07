"""GET /plants/{id}/report and GET /machines/{id}/report over the in-memory store (RLS-shaped)."""
from __future__ import annotations

import io
from datetime import date

import pytest
from openpyxl import load_workbook
from parser import Device, StoreroomItem
from rules import load_rules

from api.reports import LifecycleFact
from api.routes import reports as reports_routes
from api.routes.verdict import get_rules_dep
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def dev(name, cat, series=None, slot=None, ctl=False, fw=None):
    raw = f"{cat}/{series}" if series else cat
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=raw,
                  vendor="Rockwell Automation", firmware=fw, parent="Local", slot=slot, address=None,
                  keying=None, is_controller=ctl)


LIFECYCLE = {"1756-ENBT": "end_of_life", "1756-L61": "discontinued"}


def fake_lifecycle(s, stored):
    out = {}
    for d in stored:
        st = LIFECYCLE.get(d.device.catalog_number)
        if st:
            out[d.id] = LifecycleFact(status=st, source_url="https://example.test/lc",
                                      checked_on=date(2026, 11, 1))
    return out


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    client, who = make_client(reports_routes.router)
    app = client.app
    app.dependency_overrides[get_rules_dep] = lambda: load_rules(include_synthetic=True)
    app.dependency_overrides[reports_routes.get_report_date] = lambda: date(2026, 12, 7)
    app.dependency_overrides[reports_routes.get_company_namer] = lambda: (lambda p: "Synthetic Foods Co")
    app.dependency_overrides[reports_routes.get_lifecycle_lookup] = lambda: fake_lifecycle

    import store
    from v3_harness import FakeSession
    s = FakeSession(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    plant = store.plants.create(s, "Plant 1")
    line = store.lines.create(s, plant.id, "Line 3")
    m1 = store.machines.create(s, line.id, "Filler 3", criticality=4)
    m2 = store.machines.create(s, line.id, "Capper", criticality=2)
    store.devices.upsert_from_ingest(s, m1.id, None, [
        dev("Local", "1756-L61", "B", 0, ctl=True, fw="20.011"), dev("ENET_1", "1756-ENBT", "A", 1),
        dev("DI_Slot2", "1756-IB16", "A", 2)])
    store.devices.upsert_from_ingest(s, m2.id, None, [dev("DI_1", "1756-IB16", "A", 1)])
    room = store.storeroom.create(s, "Main stores", plant.id)
    store.storeroom.replace_items(s, room.id, [
        StoreroomItem(catalog_number="1756-IB16", raw_catalog_number="1756-IB16/A", series="A",
                      description="DI", manufacturer="Rockwell Automation", qty_on_hand=4,
                      bin_location="A1", min_qty=None, unit_cost=None)])
    return client, who, {"plant": plant, "line": line, "m1": m1, "m2": m2, "room": room, "db": db}


def test_machine_xlsx(env):
    client, _, ids = env
    r = client.get(f"/machines/{ids['m1'].id}/report", params={"format": "xlsx"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == XLSX
    assert r.headers["content-disposition"] == \
        'attachment; filename="racklore-risk-plant-1-filler-3-2026-12-07.xlsx"'
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Summary", "Devices", "Sources"]
    assert wb["Devices"].max_row == 1 + 3


def test_plant_pdf_covers_all_machines(env):
    client, _, ids = env
    r = client.get(f"/plants/{ids['plant'].id}/report", params={"format": "pdf", "paper": "letter"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="racklore-risk-plant-1-2026-12-07.pdf"'
    assert r.content.startswith(b"%PDF")


def test_plant_json_model(env):
    client, _, ids = env
    body = client.get(f"/plants/{ids['plant'].id}/report", params={"format": "json"}).json()
    assert body["cover"]["company"] == "Synthetic Foods Co"
    assert body["cover"]["scope"] == "plant"
    assert body["summary"]["devices"] == 4
    assert body["summary"]["discontinued"] == 1 and body["summary"]["end_of_life"] == 1
    assert {d["machine"] for d in body["devices"]} == {"Filler 3", "Capper"}
    assert body["summary"]["spares_checked"] is False


def test_storeroom_spares(env):
    client, _, ids = env
    body = client.get(f"/machines/{ids['m1'].id}/report",
                      params={"format": "json", "storeroom_id": str(ids["room"].id)}).json()
    rows = {d["device_name"]: d for d in body["devices"]}
    assert rows["DI_Slot2"]["spares_on_shelf"] == 4
    assert rows["ENET_1"]["spares_on_shelf"] == 0
    assert body["summary"]["spares_checked"] is True
    assert body["summary"]["no_spare"] == 2


def test_default_format_is_xlsx(env):
    client, _, ids = env
    r = client.get(f"/machines/{ids['m1'].id}/report")
    assert r.status_code == 200 and r.headers["content-type"] == XLSX


def test_bad_format_422(env):
    client, _, ids = env
    r = client.get(f"/machines/{ids['m1'].id}/report", params={"format": "docx"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "REQUEST_INVALID"


def test_other_tenant_gets_404_envelope(env):
    client, who, ids = env
    who.current = principal(tenant=TENANT_B, user=USER_B)
    for path in (f"/plants/{ids['plant'].id}/report", f"/machines/{ids['m1'].id}/report"):
        r = client.get(path, params={"format": "pdf"})
        assert r.status_code == 404
        body = r.json()
        assert body["error"]["code"] == "STORE_NOT_FOUND" and "detail" in body


def test_storeroom_from_another_plant_404(env):
    client, _, ids = env
    import store
    from v3_harness import FakeSession
    s = FakeSession(tenant_id=env[1].current.tenant_id, user_id=env[1].current.user_id)
    other = store.plants.create(s, "Plant 2")
    room = store.storeroom.create(s, "Far away", other.id)
    r = client.get(f"/machines/{ids['m1'].id}/report", params={"storeroom_id": str(room.id)})
    assert r.status_code == 404


def test_scope_required(env):
    """Real auth (not the harness override): a key without plant:read gets 403."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    client, who, ids = env
    keys = InMemoryKeyStore()
    keys.add("k-no-read", ApiKeyRecord(tenant_id=who.current.tenant_id, scopes=frozenset({"ingest:write"}),
                                       created_by=who.current.user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(reports_routes.router)
    app.dependency_overrides.update({k: v for k, v in client.app.dependency_overrides.items()
                                     if k in (get_rules_dep, reports_routes.get_report_date)})
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    c = TestClient(app, raise_server_exceptions=False)
    path = f"/plants/{ids['plant'].id}/report"
    assert c.get(path).status_code == 401
    assert c.get(path, headers={"X-API-Key": "k-no-read"}).status_code == 403


def test_too_many_devices_422(env, monkeypatch):
    client, _, ids = env
    monkeypatch.setattr(reports_routes, "MAX_REPORT_DEVICES", 2)
    r = client.get(f"/plants/{ids['plant'].id}/report")
    assert r.status_code == 422
    assert "machine" in r.json()["error"]["message"].lower()


def test_unknown_plant_404(env):
    client, _, _ = env
    assert client.get("/plants/00000000-0000-0000-0000-000000000000/report").status_code == 404
    assert client.get("/plants/not-a-uuid/report").status_code == 422
