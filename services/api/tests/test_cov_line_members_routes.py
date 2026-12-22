"""Coverage for api.routes.line_members (brief 267) on a real Postgres: a contractor's end date can be set, cleared and
changed, the line-main read needs a person, and another company's members and machines are invisible.
403 for a viewer or a key with no person, 404 for unknown rows, 422 for bad input."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import cov_pg
import pytest

from api.core.auth import Principal
from api.routes import line_members as routes


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global TOMORROW
    TOMORROW = (date.today() + timedelta(days=30)).isoformat()


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_linemembers")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def world(engine, tenants):
    from store import machines, tenant_session

    _, line = cov_pg.plant_line(engine, tenants[0], "LM plant", "LM line")
    with tenant_session(engine, tenants[0].tid, tenants[0].owner) as s:
        m = str(machines.create(s, line, "Filler").id)
    return {"line": line, "machine": m}


@pytest.fixture
def api(engine, tenants, world, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def test_update_member_sets_changes_and_clears_the_end_date(api, world, tenants):
    c, _ = api
    made = c.post(f"/lines/{world['line']}/members", json={
        "user_id": tenants[0].viewer, "role": "contractor", "display_name": "Sam Contractor", "until": TOMORROW})
    assert made.status_code in (200, 201), made.text
    mid = made.json()["id"]
    assert made.json()["until"] == TOMORROW
    later = (date.today() + timedelta(days=60)).isoformat()
    changed = c.patch(f"/line-members/{mid}", json={"until": later, "display_name": "Sam C."})
    assert changed.status_code == 200 and changed.json()["until"] == later and changed.json()["display_name"] == "Sam C."
    # a contractor needs an end date, so clearing it is refused
    assert c.patch(f"/line-members/{mid}", json={"clear_until": True}).status_code == 422
    promoted = c.patch(f"/line-members/{mid}", json={"role": "engineer", "clear_until": True})
    assert promoted.status_code == 200 and promoted.json()["until"] is None and promoted.json()["role"] == "engineer"
    assert c.patch(f"/line-members/{uuid.uuid4()}", json={"role": "viewer"}).status_code == 404


def test_line_main_for_a_machine_needs_a_person_and_the_right_company(api, world, tenants):
    c, who = api
    ok = c.get(f"/machines/{world['machine']}/line-main")
    assert ok.status_code == 200 and ok.json()["machine_id"] == world["machine"]
    assert c.get(f"/machines/{uuid.uuid4()}/line-main").status_code == 404
    cov_pg.act(who, tenants[1])
    assert c.get(f"/machines/{world['machine']}/line-main").status_code == 404
    who.current = Principal(kind="service", user_id=None, tenant_id=tenants[0].tid, scopes=cov_pg.SCOPES)
    refused = c.get(f"/machines/{world['machine']}/line-main")
    assert refused.status_code == 403 and "signed-in" in refused.json()["detail"]


def test_a_viewer_cannot_change_members_and_other_tenants_cannot_see_them(api, world, tenants):
    c, who = api
    mid = c.post(f"/lines/{world['line']}/members", json={
        "user_id": tenants[0].viewer, "role": "operator", "display_name": "Op"}).json().get("id")
    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.patch(f"/line-members/{mid or uuid.uuid4()}", json={"role": "viewer"}).status_code == 403
    cov_pg.act(who, tenants[1])
    assert c.patch(f"/line-members/{mid or uuid.uuid4()}", json={"role": "viewer"}).status_code == 404
