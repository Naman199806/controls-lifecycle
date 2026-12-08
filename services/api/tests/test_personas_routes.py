"""Persona and line ownership routes (brief 104) on in-memory stores. No database, no network.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
The DB-backed repository and its RLS are covered in packages/store/tests/test_personas_db.py.
"""
from __future__ import annotations

import pytest
import store
from personas_fake import FakePersonas

from api.routes import personas as routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, principal, install_fake_store, make_client

TECH = "00000000-0000-0000-0000-00000000cccc"
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo = FakePersonas(db)
    monkeypatch.setattr(store, "personas", repo, raising=False)
    repo.add_member(TENANT_A, USER_A, "owner")
    repo.add_member(TENANT_A, TECH, "member")
    repo.add_member(TENANT_B, USER_B, "owner")
    client, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    s = FakeSession(TENANT_A, USER_A)
    l1 = db.insert(s, "line", plant_id="p", name="Filler line 1")
    l2 = db.insert(s, "line", plant_id="p", name="Packaging line 2")
    return client, who, repo, {"l1": str(l1.id), "l2": str(l2.id)}


def as_tech(who, scopes=READ):
    who.current = principal(user=TECH, scopes=scopes)


def test_my_profile_defaults_from_tenant_role(env):
    client, who, _, _ = env
    r = client.get("/me/profile")
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["persona"], b["persona_source"], b["tenant_role"]) == ("manager", "default", "owner")
    assert b["home_line_id"] is None and b["lines"] == []
    assert b["personas"] == ["engineer", "manager", "maintenance"]
    as_tech(who)
    assert client.get("/me/profile").json()["persona"] == "engineer"


def test_switch_my_persona_and_home_line_with_read_scope(env):
    client, who, _, ids = env
    as_tech(who)                                             # a persona is a UI preference: plant:read is enough
    r = client.put("/me/profile", json={"persona": "maintenance"})
    assert r.status_code == 200, r.text
    assert (r.json()["persona"], r.json()["persona_source"]) == ("maintenance", "chosen")
    r = client.put("/me/profile", json={"home_line_id": ids["l2"]})
    assert r.json()["home_line_id"] == ids["l2"] and r.json()["persona"] == "maintenance"
    r = client.put("/me/profile", json={"home_line_id": None})
    assert r.json()["home_line_id"] is None
    assert client.put("/me/profile", json={"persona": "operator"}).status_code == 422
    r = client.delete("/me/profile")
    assert r.status_code == 200 and r.json()["persona_source"] == "default"


def test_admin_assigns_lines_and_personas(env):
    client, who, _, ids = env
    r = client.put(f"/lines/{ids['l1']}/people/{TECH}", json={"role": "owner"})
    assert r.status_code == 200, r.text
    assert r.json() == {"line_id": ids["l1"], "user_id": TECH, "role": "owner", "created_at": r.json()["created_at"],
                        "confirmed": True}
    assert client.put(f"/lines/{ids['l2']}/people/{TECH}", json={"role": "member"}).status_code == 200
    people = client.get(f"/lines/{ids['l1']}/people").json()["items"]
    assert [(p["user_id"], p["role"]) for p in people] == [(TECH, "owner")]
    r = client.put(f"/personas/members/{TECH}", json={"persona": "engineer"})
    assert r.status_code == 200 and r.json()["home_line_id"] == ids["l1"]           # first owned line
    members = client.get("/personas/members").json()["items"]
    tech = next(m for m in members if m["user_id"] == TECH)
    assert {(x["line_id"], x["role"]) for x in tech["lines"]} == {(ids["l1"], "owner"), (ids["l2"], "member")}
    assert client.delete(f"/lines/{ids['l1']}/people/{TECH}").status_code == 204
    assert client.delete(f"/lines/{ids['l1']}/people/{TECH}").status_code == 404
    assert client.put(f"/lines/{ids['l1']}/people/{TECH}", json={"role": "boss"}).status_code == 422


def test_members_cannot_assign_or_change_others(env):
    client, who, _, ids = env
    as_tech(who, WRITE)
    r = client.put(f"/lines/{ids['l1']}/people/{TECH}", json={"role": "owner"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "STORE_FORBIDDEN"
    assert client.put(f"/personas/members/{USER_A}", json={"persona": "maintenance"}).status_code == 403
    as_tech(who, READ)
    assert client.put(f"/lines/{ids['l1']}/people/{TECH}", json={"role": "owner"}).status_code == 403  # scope


def test_tenant_isolation(env):
    client, who, _, ids = env
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert client.get(f"/lines/{ids['l1']}/people").status_code == 404
    assert client.put("/me/profile", json={"home_line_id": ids["l1"]}).status_code == 404
    assert client.put(f"/personas/members/{TECH}", json={"persona": "manager"}).status_code == 404
    assert [m["user_id"] for m in client.get("/personas/members").json()["items"]] == [USER_B]


def test_engineer_picks_several_lines_then_admin_confirms(env):
    client, who, _, ids = env
    as_tech(who)
    r = client.put("/me/lines", json={"line_ids": [ids["l1"], ids["l2"]]})
    assert r.status_code == 200, r.text
    assert [(x["line_id"], x["confirmed"]) for x in r.json()["lines"]] == [(ids["l1"], False), (ids["l2"], False)]
    assert r.json()["home_line_id"] == ids["l1"]
    assert client.put("/me/lines", json={"line_ids": [ids["l2"]]}).json()["lines"][0]["line_id"] == ids["l2"]
    who.current = principal(scopes=WRITE)
    assert client.put(f"/lines/{ids['l2']}/people/{TECH}", json={"role": "owner"}).json()["confirmed"] is True
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert client.put("/me/lines", json={"line_ids": [ids["l1"]]}).status_code == 404
