"""E2E (brief 342): saved views and part places on a real Postgres with RLS. A technician taps a part onto a machine and
another person sees who put it there; an operator, who gets no spares on the card, sees and places none; another company
sees nothing. Synthetic data only.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_zz_line_3d.py
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")

SCOPES = frozenset({"plant:read", "plant:write"})


@pytest.fixture(scope="module")
def engine():
    from v1_support import migrated_engine

    eng = migrated_engine()
    yield eng
    eng.dispose()


def test_views_and_part_places(engine, monkeypatch):
    from v1_support import make_tenant, seed_plant
    from v3_harness import make_client, principal

    from api.routes import line_3d, machine_summary

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    machine_summary.people.clear()
    machine_summary.roles.clear()
    tenant, ana = make_tenant(engine, f"Sample Juice {uuid.uuid4().hex[:6]}")
    other, eve = make_tenant(engine, f"Sample Dairy {uuid.uuid4().hex[:6]}")
    _, line, machine = seed_plant(engine, tenant, machine="Filler")
    ben, olga = str(uuid.uuid4()), str(uuid.uuid4())
    with engine.begin() as c:
        for uid in (ben, olga):
            c.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                      {"t": tenant, "u": uid})
        for uid, role in ((ben, "maintenance"), (olga, "operator")):
            c.execute(text("insert into line_member (tenant_id, line_id, user_id, role, display_name) values (:t, :l, :u, :r, :r)"),
                      {"t": tenant, "l": line, "u": uid, "r": role})
    client, who = make_client(line_3d.router)

    def as_(user, company=tenant):
        who.current = principal(tenant=company, user=user, scopes=SCOPES)
        return client

    view = {"name": "Filler end", "view": "walk", "position": [1, 1.7, 9], "target": [1, 1.7, 2]}
    assert as_(ana).post(f"/lines/{line}/views", json=view).status_code == 200
    assert as_(ana).post(f"/lines/{line}/views", json={**view, "view": "top"}).status_code == 200  # replaces
    assert as_(ana).post(f"/lines/{line}/named-views", json={**view, "name": "Whole line"}).status_code == 200
    mine = as_(ana).get(f"/lines/{line}/views").json()["views"]
    assert sorted((v["name"], v["view"], v["mine"]) for v in mine) == [("Filler end", "top", True), ("Whole line", "walk", False)]
    assert [v["name"] for v in as_(ben).get(f"/lines/{line}/views").json()["views"]] == ["Whole line"]
    assert as_(ben).delete(f"/lines/{line}/views/{mine[-1]['id']}").status_code == 404
    assert as_(eve, other).get(f"/lines/{line}/views").status_code == 404

    url = f"/machines/{machine}/part-places"
    body = {"catalog_number": "1756-l83e", "x": 0.5, "y": 0.4, "z": 0, "your_name": "Sample tech"}
    put = as_(ben).put(url, json=body)
    assert put.status_code == 200, put.text
    assert as_(ben).put(url, json={**body, "y": 0.9, "your_name": "Ben again"}).status_code == 200  # moved, not doubled
    (place,) = as_(ana).get(url).json()["places"]
    assert (place["catalog_number"], place["y"], place["placed_by"]) == ("1756-L83E", 0.9, "Ben again") and place["placed_at"]
    assert as_(olga).get(url).json() == {"places": [], "can_place": False}
    assert as_(olga).put(url, json=body).status_code == 403
    assert as_(eve, other).get(url).status_code == 404
    assert as_(eve, other).put(url, json=body).status_code == 404
    assert as_(ben).delete(url, params={"catalog_number": "1756-L83E"}).json()["places"] == []
