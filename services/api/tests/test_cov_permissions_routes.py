"""Coverage for api.routes.permissions (brief 267): the matrix, session timeout and no-login links on a real Postgres.
403 for a viewer, 404 for unknown rows, 422 for bad input, and another tenant never sees these rows."""
from __future__ import annotations

import uuid

import cov_pg
import pytest

from api.routes import permissions as routes


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_permissions")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture
def api(engine, tenants, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def test_matrix_read_shows_me_and_teams(api):
    c, _ = api
    r = c.get("/settings/permissions")
    assert r.status_code == 200
    b = r.json()
    assert b["me"]["tenant_admin"] is True
    assert b["roles"] and b["domains"] and b["matrix"] and b["rules"]
    assert "permissions.edit" in b["admin_only"]


def test_put_overrides_tightens_then_clears_and_validates(api):
    c, _ = api
    ok = c.put("/settings/permissions", json={"overrides": [{"action": "tickets.close", "role": "maintenance"}]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["overrides"] == [{"action": "tickets.close", "role": "maintenance", "team_id": None}]
    assert c.get("/settings/permissions").json()["matrix"]
    bad_action = c.put("/settings/permissions", json={"overrides": [{"action": "nope.nope", "role": "maintenance"}]})
    assert bad_action.status_code == 422
    bad_role = c.put("/settings/permissions", json={"overrides": [{"action": "tickets.close", "role": "wizard"}]})
    assert bad_role.status_code == 422
    # a role that never had the permission cannot be "removed" from it
    assert c.put("/settings/permissions",
                 json={"overrides": [{"action": "tickets.close", "role": "quality"}]}).status_code == 422
    unknown_team = c.put("/settings/permissions", json={"overrides": [
        {"action": "tickets.close", "role": "maintenance", "team_id": str(uuid.uuid4())}]})
    assert unknown_team.status_code == 404
    cleared = c.put("/settings/permissions", json={"overrides": []})
    assert cleared.status_code == 200 and cleared.json()["overrides"] == []


def test_put_overrides_rejects_oversized_list_and_bad_body(api):
    c, _ = api
    assert c.put("/settings/permissions", json={}).status_code == 422
    too_many = [{"action": "tickets.close", "role": "maintenance"}] * 500
    assert c.put("/settings/permissions", json={"overrides": too_many}).status_code == 422


def test_viewer_cannot_edit_matrix_security_or_links(api, tenants):
    c, who = api
    cov_pg.act(who, tenants[0], role="viewer")
    assert c.put("/settings/permissions", json={"overrides": []}).status_code == 403
    pid = uuid.uuid4()
    assert c.put(f"/plants/{pid}/security", json={"session_timeout_minutes": 60}).status_code == 403
    assert c.post("/settings/links", json={"plant_id": str(pid), "kind": "board", "your_name": "V"}).status_code == 403
    assert c.delete(f"/settings/links/{uuid.uuid4()}").status_code == 403
    # reading the links list needs admin inside the store
    assert c.get("/settings/links").status_code == 403


def test_missing_scope_is_403(api, tenants):
    c, who = api
    cov_pg.act(who, tenants[0], scopes=frozenset())
    assert c.get("/settings/permissions").status_code == 403
    assert c.get("/settings/links").status_code == 403


def test_security_default_set_and_bounds(api, engine, tenants):
    c, _ = api
    pid, _line = cov_pg.plant_line(engine, tenants[0])
    got = c.get(f"/plants/{pid}/security").json()
    assert got["session_timeout_minutes"] == 480 and got["min"] == 15 and got["max"] == 1440
    put = c.put(f"/plants/{pid}/security", json={"session_timeout_minutes": 120})
    assert put.status_code == 200 and put.json()["session_timeout_minutes"] == 120
    assert c.get(f"/plants/{pid}/security").json()["session_timeout_minutes"] == 120
    assert c.put(f"/plants/{pid}/security", json={"session_timeout_minutes": 5}).status_code == 422
    assert c.put(f"/plants/{pid}/security", json={"session_timeout_minutes": 99999}).status_code == 422
    assert c.put(f"/plants/{uuid.uuid4()}/security", json={"session_timeout_minutes": 60}).status_code == 404


def test_security_is_not_visible_to_another_tenant(api, engine, tenants):
    c, who = api
    pid, _ = cov_pg.plant_line(engine, tenants[0], plant="Secret plant")
    assert c.put(f"/plants/{pid}/security", json={"session_timeout_minutes": 30}).status_code == 200
    cov_pg.act(who, tenants[1])
    assert c.put(f"/plants/{pid}/security", json={"session_timeout_minutes": 60}).status_code == 404
    # tenant B reads the default, not tenant A's 30
    assert c.get(f"/plants/{pid}/security").json()["session_timeout_minutes"] == 480


def test_links_create_list_revoke_and_isolate(api, engine, tenants):
    c, who = api
    pid, _ = cov_pg.plant_line(engine, tenants[0], plant="Links plant")
    made = c.post("/settings/links", json={"plant_id": pid, "kind": "board", "label": "Shift board", "your_name": "Ana"})
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["path"].startswith("/tickets/board/") and body["expires_at"]
    listing = c.get("/settings/links").json()
    assert listing["defaults"] == {"board_days": 30, "guest_days": 7}
    ids = [i["id"] for i in listing["items"]]
    assert body["id"] in ids
    # a second board link for the same plant revokes the first
    second = c.post("/settings/links", json={"plant_id": pid, "kind": "board", "your_name": "Ana", "days": 10}).json()
    active = [i["id"] for i in c.get("/settings/links").json()["items"]]
    assert second["id"] in active and body["id"] not in active
    inactive = [i["id"] for i in c.get("/settings/links", params={"include_inactive": "true"}).json()["items"]]
    assert body["id"] in inactive
    # tenant B sees none of it and cannot revoke it
    cov_pg.act(who, tenants[1])
    assert c.get("/settings/links", params={"include_inactive": "true"}).json()["items"] == []
    assert c.delete(f"/settings/links/{second['id']}").status_code == 404
    cov_pg.act(who, tenants[0])
    assert c.delete(f"/settings/links/{second['id']}").status_code == 204
    assert c.delete(f"/settings/links/{uuid.uuid4()}").status_code == 404


def test_link_validation_and_guest_rules(api, engine, tenants):
    c, _ = api
    pid, _ = cov_pg.plant_line(engine, tenants[0], plant="Guest plant")
    assert c.post("/settings/links", json={"plant_id": pid, "kind": "other", "your_name": "A"}).status_code == 422
    assert c.post("/settings/links", json={"plant_id": pid, "kind": "board", "your_name": ""}).status_code == 422
    assert c.post("/settings/links", json={"plant_id": pid, "kind": "board", "your_name": "A", "days": 0}).status_code == 422
    assert c.post("/settings/links", json={"plant_id": pid, "kind": "guest", "your_name": "A"}).status_code == 422
    assert c.post("/settings/links", json={"plant_id": pid, "kind": "guest", "your_name": "A",
                                           "ticket_id": str(uuid.uuid4())}).status_code == 404
