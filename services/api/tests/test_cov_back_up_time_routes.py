"""Coverage for api.routes.back_up_time (brief 267) on a real Postgres: the estimate for a line, for an incident, and
the error answers. 404 for an incident of another company or none, 422 for an incident with no line, 403 without scope."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import cov_pg
import pytest
from sqlalchemy import text

from api.routes import back_up_time as routes

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_backup")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def world(engine, tenants):
    from store import machines, tenant_session

    a = tenants[0]
    _, line = cov_pg.plant_line(engine, a, "Backup plant", "Backup line")
    with tenant_session(engine, a.tid, a.owner) as s:
        m = str(machines.create(s, line, "Filler").id)
    ids = {"with_line": str(uuid.uuid4()), "with_machine": str(uuid.uuid4()), "orphan": str(uuid.uuid4())}
    with engine.begin() as c:
        for key, (lid, mid) in {"with_line": (line, None), "with_machine": (None, m), "orphan": (None, None)}.items():
            c.execute(text("insert into incident (id, tenant_id, title, started_at, line_id, machine_id, fault_code) "
                           "values (:i, :t, 'Stop', :s, :l, :m, 'E-101')"),
                      {"i": ids[key], "t": a.tid, "s": datetime(2026, 12, 9, 6, tzinfo=timezone.utc), "l": lid, "m": mid})
    return {"line": line, "machine": m, **ids}


@pytest.fixture
def api(engine, tenants, world, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    c.app.dependency_overrides[routes.get_back_up_now] = lambda: NOW
    cov_pg.act(who, tenants[0])
    return c, who


def test_estimate_for_a_line_with_and_without_a_machine(api, world):
    c, _ = api
    r = c.get("/back-up-time", params={"line_id": world["line"], "machine_id": world["machine"], "fault_code": "E-101"})
    assert r.status_code == 200, r.text
    assert r.json()["line_id"] == world["line"] and r.json()["machine_id"] == world["machine"]
    line_only = c.get("/back-up-time", params={"line_id": world["line"], "at": "2026-12-09T06:00:00"})     # naive time is UTC
    assert line_only.status_code == 200 and line_only.json()["machine_id"] is None
    assert c.get("/back-up-time").status_code == 422


def test_estimate_for_incidents(api, world):
    c, _ = api
    by_line = c.get(f"/back-up-time/incidents/{world['with_line']}")
    assert by_line.status_code == 200 and by_line.json()["line_id"] == world["line"]
    by_machine = c.get(f"/back-up-time/incidents/{world['with_machine']}")
    assert by_machine.status_code == 200 and by_machine.json()["machine_id"] == world["machine"]
    orphan = c.get(f"/back-up-time/incidents/{world['orphan']}")
    assert orphan.status_code == 422 and "no line" in orphan.json()["detail"]
    assert c.get(f"/back-up-time/incidents/{uuid.uuid4()}").status_code == 404


def test_other_tenants_and_missing_scope(api, world, tenants):
    c, who = api
    cov_pg.act(who, tenants[1])
    assert c.get(f"/back-up-time/incidents/{world['with_line']}").status_code == 404
    assert c.get("/back-up-time", params={"line_id": world["line"]}).status_code == 404
    cov_pg.act(who, tenants[0], scopes=frozenset())
    assert c.get("/back-up-time", params={"line_id": world["line"]}).status_code == 403
    assert c.get(f"/back-up-time/incidents/{world['with_line']}").status_code == 403
