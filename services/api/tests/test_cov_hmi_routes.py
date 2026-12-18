"""Coverage for api.routes.hmi (brief 267) on a real Postgres: alarm-map review and live watch for a machine, and
what another company or a read-only key gets. 404 for an unknown machine, 403 without scope."""
from __future__ import annotations

import uuid

import cov_pg
import pytest

from api.routes import hmi as routes


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_hmi")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def world(engine, tenants):
    from store import machines, tenant_session

    _, line = cov_pg.plant_line(engine, tenants[0], "HMI plant", "HMI line")
    with tenant_session(engine, tenants[0].tid, tenants[0].owner) as s:
        return {"machine": str(machines.create(s, line, "Filler").id)}


@pytest.fixture
def api(engine, tenants, world, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def test_review_and_live_watch_of_a_machine_without_data(api, world):
    c, _ = api
    m = world["machine"]
    review = c.get(f"/machines/{m}/hmi/alarm-maps/review")
    assert review.status_code == 200, review.text
    assert isinstance(review.json(), dict)
    watch = c.get(f"/machines/{m}/live-watch")
    assert watch.status_code == 200, watch.text
    assert isinstance(watch.json(), dict)


def test_unknown_and_foreign_machines_are_404(api, world, tenants):
    c, who = api
    ghost = uuid.uuid4()
    for path in ("hmi/alarm-maps/review", "live-watch"):
        assert c.get(f"/machines/{ghost}/{path}").status_code == 404, path
    cov_pg.act(who, tenants[1])
    for path in ("hmi/alarm-maps/review", "live-watch"):
        assert c.get(f"/machines/{world['machine']}/{path}").status_code == 404, path


def test_missing_scope_is_403(api, world, tenants):
    c, who = api
    cov_pg.act(who, tenants[0], scopes=frozenset())
    assert c.get(f"/machines/{world['machine']}/hmi/alarm-maps/review").status_code == 403
    assert c.get(f"/machines/{world['machine']}/live-watch").status_code == 403
