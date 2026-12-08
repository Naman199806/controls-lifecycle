"""E2E (brief 100): the OEM and integrator portal, both sides of the network.

  * always (CI): auth separation over HTTP (a plant token is refused by every OEM route, an OEM token by every
    plant route) and the k-anonymity rule on a synthetic field history: what three plants share becomes
    aggregates only, a fourth plant that never opted in adds nothing, two plants are never enough.
  * with STORE_TEST_DATABASE_URL: the full flow on Postgres with RLS. An operator invites an OEM, its owner
    signs up with the code, lists a model and publishes a fault-code set and an urgent service bulletin. Three
    plants running that model see both on their line (the fault codes labelled "Published by <OEM>", ranked
    above AI), opt in to sharing, and the OEM refreshes field stats: top fault codes, part intervals, MTBF and
    root-cause categories, each over 3 plants, with no plant name, person or free text. One plant revokes,
    and the next refresh shows nothing. The OEM user reads no tenant table at any point.
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

from test_oem_routes import (  # noqa: E402  (shared HTTP helpers: signed tokens, app, synthetic plants)
    ADMIN_KEY, OEM_SCOPES, PLANT_SCOPES, bearer, make_app, new_plant, onboard_oem, token,
)


def test_auth_scopes_keep_the_two_sides_apart():
    c = make_app()
    plant = bearer(token(str(uuid.uuid4()), tenant=str(uuid.uuid4()), scopes=PLANT_SCOPES))
    oem_user = bearer(token(str(uuid.uuid4()), scopes=OEM_SCOPES))
    assert c.get("/oem/me", headers=plant).status_code == 403
    assert c.get(f"/oem/orgs/{uuid.uuid4()}/field-stats", headers=plant).status_code == 403
    assert c.get("/oem-sharing", headers=oem_user).status_code == 401
    assert c.get(f"/lines/{uuid.uuid4()}/oem/fault-codes", params={"machine_id": str(uuid.uuid4())},
                 headers=oem_user).status_code == 401


def test_field_history_becomes_anonymous_aggregates():
    from rules import anonymise

    history = {"E-101": 3, "E-55": 1}
    plants = [anonymise.PlantContribution(plant_key=f"tenant-{i}", model="FX-200", fault_counts=history,
                                          part_intervals_days={"1756-IF8": [30.0 + i]}, failures=4,
                                          operating_days=365, fix_categories={"E-101": {"machine": 1}})
              for i in range(3)]
    loner = anonymise.PlantContribution(plant_key="tenant-x", model="FX-200", fault_counts={"E-999": 50})
    out = anonymise.aggregate([*plants, loner])
    keys = {(s.kind, s.key) for s in out.stats}
    assert {("fault_code", "E101"), ("fault_code", "E55"), ("part_interval", "1756-IF8"), ("mtbf", ""),
            ("common_fix", "E101")} <= keys
    assert ("fault_code", "E999") not in keys and out.suppressed >= 1
    assert all(s.plant_count >= 3 for s in out.stats) and "tenant-" not in repr(out)
    assert anonymise.aggregate(plants[:2]).stats == ()


def test_full_portal_flow_on_postgres(engine_and_client):
    engine, client = engine_and_client
    name = f"Krones E2E {uuid.uuid4().hex[:6]}"
    org_id, oem_uid, h = onboard_oem(client, engine, name)
    pid = client.post(f"/oem/orgs/{org_id}/products", json={"model": "FX-200", "family": "Fillers"},
                      headers=h).json()["id"]
    hist = [("E-101", 60, "1756-IF8", "machine"), ("E-101", 20, "1756-IF8", "machine"), ("F-7", 3, None, None)]
    plants = [new_plant(engine, name, "fx-200", incidents=hist, name=f"Confidential Plant {i}") for i in range(3)]

    fc = client.post(f"/oem/orgs/{org_id}/publications", headers=h, json={
        "product_id": pid, "kind": "fault_code_set", "title": "FX-200 alarm list rev C",
        "body": {"codes": [{"code": "E-101", "meaning": "Infeed jam", "causes": ["Bottle down at star wheel"],
                            "remedy": "Clear the infeed with the guard open and the machine locked out"}]}}).json()
    client.post(f"/oem/publications/{fc['id']}/publish", headers=h)
    sb = client.post(f"/oem/orgs/{org_id}/publications", headers=h, json={
        "product_id": pid, "kind": "service_bulletin", "title": "SB-12 star wheel bearing", "severity": "urgent",
        "body": {"summary": "Bearing lot 7 wears early", "action": "Inspect at next stop"}}).json()
    published = client.post(f"/oem/publications/{sb['id']}/publish", headers=h).json()
    assert published["reach"] == {"k": 3, "plants": 3, "fewer_than_k": False}

    for p in plants:
        bl = client.get(f"/lines/{p['line']}/oem/bulletins", headers=p["h"]).json()["items"]
        assert [b["publication"]["title"] for b in bl] == ["SB-12 star wheel bearing"]
        codes = client.get(f"/lines/{p['line']}/oem/fault-codes", params={"machine_id": p["machine"], "code": "E101"},
                           headers=p["h"]).json()["items"]
        assert codes[0]["source_label"] == f"Published by {name}" and codes[0]["origin"] == "oem"
        r = client.put(f"/oem-sharing/{org_id}", headers=p["h"],
                       json={"fault_counts": True, "part_failures": True, "mtbf": True, "fixes": True})
        assert r.json()["opted_in"]

    assert client.post(f"/oem/orgs/{org_id}/field-stats/refresh", headers=h).json()["enough_plants"]
    stats = client.get(f"/oem/orgs/{org_id}/field-stats", headers=h)
    items = stats.json()["items"]
    top = [s for s in items if s["kind"] == "fault_code"]
    assert top[0]["key"] == "E101" and top[0]["event_count"] == 6 and top[0]["plant_count"] == 3
    assert any(s["kind"] == "part_interval" and s["value"] == 40.0 for s in items)
    assert any(s["kind"] == "common_fix" and s["category"] == "machine" for s in items)
    for secret in ("Confidential Plant", "Jim", "Filler 3", *[p["tenant"] for p in plants]):
        assert secret not in stats.text

    from sqlalchemy import text
    from store import oem as store_oem
    with store_oem.oem_session(engine, oem_uid) as s:
        for table in ("tenant", "machine", "incident", "problem_report", "tenant_oem_share"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0, table

    client.delete(f"/oem-sharing/{org_id}", headers=plants[0]["h"])
    client.post(f"/oem/orgs/{org_id}/field-stats/refresh", headers=h)
    assert client.get(f"/oem/orgs/{org_id}/field-stats", headers=h).json()["items"] == []
    assert client.post("/oem/orgs", json={"name": name}, headers={"X-API-Key": ADMIN_KEY}).status_code == 422


@pytest.fixture
def engine_and_client(monkeypatch):
    from test_oem_routes import open_engine

    eng = open_engine()                                       # same migration bootstrap as the route tests
    monkeypatch.setattr("api.db.get_engine", lambda: eng)
    monkeypatch.setattr("api.routes.oem.get_engine", lambda: eng)
    try:
        yield eng, make_app()
    finally:
        eng.dispose()
