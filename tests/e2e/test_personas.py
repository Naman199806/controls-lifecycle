"""E2E (brief 104): role workspaces across the API.

The plant owner creates a plant and two lines, sees the manager persona by default (tenant role owner), makes a
technician the owner of one line and a member of the other. The technician's profile then defaults to engineer
with that owned line as home (the web lands them on /lines/{home}); they switch themselves to maintenance (a UI
preference: read scope is enough) and can neither assign lines nor change the owner's persona. Another tenant
sees none of it. In-memory store stand-ins (services/api/tests); the real store and its RLS are covered in
packages/store/tests/test_personas_db.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

TECH = "00000000-0000-0000-0000-00000000cccc"


@pytest.fixture
def api(monkeypatch):
    import store
    from personas_fake import FakePersonas
    from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

    from api.routes import personas, plants

    db = install_fake_store(monkeypatch)
    repo = FakePersonas(db)
    monkeypatch.setattr(store, "personas", repo, raising=False)
    repo.add_member(TENANT_A, USER_A, "owner")
    repo.add_member(TENANT_A, TECH, "member")
    repo.add_member(TENANT_B, USER_B, "owner")
    client, who = make_client(plants.router, personas.router)
    rw = frozenset({"plant:read", "plant:write"})
    users = {
        "owner": principal(scopes=rw),
        "tech": principal(user=TECH, scopes=frozenset({"plant:read"})),
        "tech_rw": principal(user=TECH, scopes=rw),
        "other": principal(tenant=TENANT_B, user=USER_B, scopes=rw),
    }

    def as_(name):
        who.current = users[name]
        return client

    return as_


def test_role_workspaces_flow(api):
    c = api("owner")
    plant = c.post("/plants", json={"name": "Akron Assembly"}).json()
    filler = c.post(f"/plants/{plant['id']}/lines", json={"name": "Filler line 1"}).json()
    pack = c.post(f"/plants/{plant['id']}/lines", json={"name": "Packaging line 2"}).json()
    assert filler.get("id") and pack.get("id"), (filler, pack)

    me = c.get("/me/profile").json()
    assert (me["persona"], me["persona_source"]) == ("manager", "default")        # owner -> plant scorecard

    assert c.put(f"/lines/{filler['id']}/people/{TECH}", json={"role": "owner"}).status_code == 200
    assert c.put(f"/lines/{pack['id']}/people/{TECH}", json={"role": "member"}).status_code == 200

    t = api("tech").get("/me/profile").json()
    assert (t["persona"], t["home_line_id"]) == ("engineer", filler["id"])          # lands on the line they own
    assert {(x["line_id"], x["role"]) for x in t["lines"]} == {(filler["id"], "owner"), (pack["id"], "member")}

    t = api("tech").put("/me/profile", json={"persona": "maintenance"}).json()
    assert (t["persona"], t["persona_source"], t["home_line_id"]) == ("maintenance", "chosen", filler["id"])

    tw = api("tech_rw")
    assert tw.put(f"/lines/{pack['id']}/people/{TECH}", json={"role": "owner"}).status_code == 403
    assert tw.put(f"/personas/members/00000000-0000-0000-0000-00000000aaaa", json={"persona": "maintenance"}).status_code == 403

    team = {m["user_id"]: m for m in api("owner").get("/personas/members").json()["items"]}
    assert team[TECH]["persona"] == "maintenance" and team[TECH]["home_line_id"] == filler["id"]

    o = api("other")
    assert o.get(f"/lines/{filler['id']}/people").status_code == 404
    assert [m["user_id"] for m in o.get("/personas/members").json()["items"]] == ["00000000-0000-0000-0000-00000000bbbb"]
