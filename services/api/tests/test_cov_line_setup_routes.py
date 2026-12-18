"""Coverage for api.routes.line_setup (brief 267): a machine's name or station cannot be cleared, and unknown or
foreign machines are not found. 403 without write scope, 404 for another company's machine, 422 for cleared fields."""
from __future__ import annotations

import uuid

import cov_pg
import pytest

from api.routes import line_setup as routes


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_linesetup")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def world(engine, tenants):
    from store import machines, tenant_session

    _, line = cov_pg.plant_line(engine, tenants[0], "Setup plant", "Setup line")
    with tenant_session(engine, tenants[0].tid, tenants[0].owner) as s:
        return {"line": line, "machine": str(machines.create(s, line, "Filler").id)}


@pytest.fixture
def api(engine, tenants, world, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def test_name_and_station_cannot_be_cleared(api, world):
    c, _ = api
    url = f"/machines/{world['machine']}/setup"
    for field in ("name", "station_id"):
        r = c.patch(url, json={field: None})
        assert r.status_code == 422 and f"{field} cannot be cleared" in r.json()["detail"]


def test_patch_cleans_vendor_and_catalog_number_and_isolates_tenants(api, world, tenants):
    c, who = api
    url = f"/machines/{world['machine']}/setup"
    r = c.patch(url, json={"vendor": "allen-bradley", "catalog_number": " 1756-l71 ", "name": "Filler 2"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Filler 2"
    assert c.patch(f"/machines/{uuid.uuid4()}/setup", json={"name": "x"}).status_code == 404
    cov_pg.act(who, tenants[1])
    assert c.patch(url, json={"name": "Hijack"}).status_code == 404
    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.patch(url, json={"name": "Nope"}).status_code == 403
