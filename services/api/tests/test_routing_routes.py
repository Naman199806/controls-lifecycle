"""Routing routes (brief 200): validation without a database; the real flow with RLS on a Postgres (skips without
STORE_TEST_DATABASE_URL; give each module a fresh database). The routers are not registered in api.main yet
(lead-owned), so these tests mount them on their own app."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import routing as routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def person(name, uid=None):
    return {"user_id": str(uid or uuid.uuid4()), "name": name}


# ---- without a database -----------------------------------------------------------------------------

def test_validation_and_scopes():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    plant, tid, team = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    assert c.post(f"/plants/{plant}/teams", json={"name": ""}).status_code == 422
    assert c.put(f"/plants/{plant}/routing/rules", json={"rules": [{"label": "", "team_id": str(team)}]}).status_code == 422
    assert c.put(f"/plants/{plant}/routing/rules", json={"rules": [{"label": "x", "kinds": ["poem"], "team_id": str(team)}]}).status_code == 422
    assert c.put(f"/plants/{plant}/routing/settings", json={"escalation_minutes": 2}).status_code == 422
    assert c.put(f"/plants/{plant}/routing/settings", json={"shifts": [{"id": "a", "label": "A", "start": "6:00", "end": "14:00"}]}).status_code == 422
    assert c.post(f"/tickets/{tid}/hand-back", json={"your_name": "E", "reason": ""}).status_code == 422
    assert c.post(f"/tickets/{tid}/reassign", json={"your_name": "E", "reason": "x"}).status_code == 422          # needs `to`
    assert c.post(f"/tickets/{tid}/hand-off", json={"your_name": "E", "team_id": str(team), "mode": "maybe"}).status_code == 422
    assert c.post(f"/plants/{plant}/access-links", json={"your_name": "E", "kind": "guest", "days": 15}).status_code == 422
    assert c.post(f"/plants/{plant}/access-links", json={"your_name": "E", "kind": "carrier-pigeon"}).status_code == 422
    who.current = principal(scopes=READ)
    assert c.post(f"/tickets/{tid}/take", json={"your_name": "E"}).status_code == 403
    assert c.put(f"/plants/{plant}/routing/rules", json={"rules": []}).status_code == 403
    assert c.delete(f"/access-links/{tid}").status_code == 403


def test_public_routes_answer_one_404_for_any_bad_token(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(routes.public_router)
    c = TestClient(app)
    monkeypatch.setattr(routes, "_resolve", lambda token, kind: (_ for _ in ()).throw(routes.HTTPException(404, "This link is not valid.")))
    for path in ("/public/board/rlk_x", "/public/guest/rlk_x"):
        assert c.get(path).status_code == 404
    assert c.post("/public/guest/rlk_x/comments", json={"text": "hi"}).status_code == 404
    assert c.post("/public/guest/rlk_x/comments", json={"text": ""}).status_code == 422


# ---- on a real database -----------------------------------------------------------------------------

def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.team')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0200_teams_routing.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def world(engine, monkeypatch):
    """Tenant A: an owner (admin), Ravi (Controls), Lena (Quality); one plant with one machine."""
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    users: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Routing {uuid.uuid4().hex[:6]}"}).scalar_one())
        for key, role in (("boss", "owner"), ("ravi", "member"), ("lena", "member"), ("stranger", "member")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tid, "u": uid, "r": role})
            users[key] = (tid, str(uid))
    with tenant_session(engine, *users["boss"]) as s:
        p = plants.create(s, "Plant 1")
        machine = machines.create(s, lines.create(s, p.id, "Line 1").id, "Filler").id
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    from api.routes import tickets as ticket_routes
    c, who = make_client(routes.router, ticket_routes.router, routes.public_router)

    def as_(key, scopes=WRITE):
        who.current = principal(tenant=users[key][0], user=users[key][1], scopes=scopes)
        return c

    return as_, users, str(p.id), str(machine), engine


def test_setup_is_admin_only_and_the_whole_flow_works(world):
    as_, users, plant, machine, engine = world
    boss = as_("boss")
    cfg = boss.get(f"/plants/{plant}/routing").json()
    teams = {t["name"]: t for t in cfg["teams"]}
    assert list(teams) == ["Maintenance", "Controls", "Quality", "Rework", "Production", "Engineering"] and cfg["settings"]["escalation_minutes"] == 30
    p = lambda key, name: person(name, users[key][1])
    assert boss.put(f"/plants/{plant}/teams/{teams['Controls']['id']}", json={"name": "Controls", "lead": p("boss", "Erin Boss"), "members": [p("ravi", "Ravi Menon")]}).status_code == 200
    assert boss.put(f"/plants/{plant}/teams/{teams['Quality']['id']}", json={"name": "Quality", "members": [p("lena", "Lena Fischer")]}).status_code == 200
    assert boss.put(f"/plants/{plant}/routing/owners", json={"machine_id": machine, "team_id": teams["Controls"]["id"], "shift_id": "*", "owner": p("ravi", "Ravi Menon")}).status_code == 204
    # A plain member cannot change the setup.
    ravi = as_("ravi")
    assert ravi.post(f"/plants/{plant}/teams", json={"name": "Spies"}).status_code == 403
    assert ravi.put(f"/plants/{plant}/routing/settings", json={"escalation_minutes": 10}).status_code == 403
    assert ravi.post(f"/plants/{plant}/access-links", json={"your_name": "Ravi", "kind": "board"}).status_code == 403
    boss = as_("boss")
    assert boss.delete(f"/teams/{teams['Controls']['id']}").status_code == 422     # rules still send to it

    t = boss.post(f"/plants/{plant}/tickets", json={"title": "Servo fault on filler", "your_name": "Erin", "owner": p("boss", "Erin Boss"),
                                                    "priority": "high", "fault_code": "F-412", "machine_id": machine}).json()
    routed = boss.post(f"/tickets/{t['id']}/route", json={"your_name": "Erin"})
    assert routed.status_code == 200, routed.text
    r = routed.json()
    assert r["team"] == "Controls" and r["routing"]["reason"].startswith("Controls · Ravi (owns Filler") and r["assignees"][0]["name"] == "Ravi Menon"

    # Ravi takes... it is offered to him: accept = take. A stranger may not.
    assert as_("stranger").post(f"/tickets/{t['id']}/take", json={"your_name": "Sam"}).status_code in (409, 422)
    assert as_("ravi").post(f"/tickets/{t['id']}/take", json={"your_name": "Ravi Menon"}).json()["routing"]["accepted_at"]

    # Needs Quality sign-off: it moves, cannot close, Lena releases it, it comes back.
    ho = as_("ravi").post(f"/tickets/{t['id']}/hand-off", json={"your_name": "Ravi Menon", "team_id": teams["Quality"]["id"], "mode": "signoff",
                                                                "label": "Quality release of the first parts", "note": "Parts 1 to 12"})
    assert ho.status_code == 200 and ho.json()["team"] == "Quality"
    assert as_("boss").post(f"/tickets/{t['id']}/status", json={"your_name": "Erin", "status": "done"}).status_code == 409
    from store import routing as store_routing, tenant_session
    with tenant_session(engine, *users["boss"]) as s:
        so = store_routing.open_signoffs(s, uuid.UUID(t["id"]))[0]["id"]
    assert as_("ravi").post(f"/ticket-signoffs/{so}/release", json={"your_name": "Ravi Menon"}).status_code in (409, 422)
    back = as_("lena").post(f"/ticket-signoffs/{so}/release", json={"your_name": "Lena Fischer"})
    assert back.status_code == 200 and back.json()["team"] == "Controls"
    assert as_("boss").post(f"/tickets/{t['id']}/status", json={"your_name": "Erin", "status": "done"}).status_code == 200


def test_board_and_guest_links_over_http(world):
    as_, users, plant, machine, _ = world
    boss = as_("boss")
    p = person("Erin Boss", users["boss"][1])
    t = boss.post(f"/plants/{plant}/tickets", json={"title": "Drive trips", "your_name": "Erin", "owner": p, "machine_id": machine, "description": "On nights"}).json()
    hidden = boss.post(f"/plants/{plant}/tickets", json={"title": "HR matter", "your_name": "Erin", "owner": p, "restricted": True}).json()
    board = boss.post(f"/plants/{plant}/access-links", json={"your_name": "Erin", "kind": "board"}).json()
    guest = boss.post(f"/plants/{plant}/access-links", json={"your_name": "Erin", "kind": "guest", "ticket_id": t["id"], "label": "OEM tech", "days": 3}).json()
    assert board["token"].startswith("rlk_") and guest["path"] == f"/tickets/guest/{guest['token']}"
    assert boss.post(f"/plants/{plant}/access-links", json={"your_name": "Erin", "kind": "guest", "ticket_id": hidden["id"]}).status_code in (409, 422)
    # No login on the public pages: the token is the access.
    anon = boss
    resp = anon.get(f"/public/board/{board['token']}")
    assert resp.status_code == 200, resp.text
    titles = [i["title"] for i in resp.json()["items"]]
    assert "Drive trips" in titles and "HR matter" not in titles
    assert anon.get(f"/public/board/{guest['token']}").status_code == 404           # a guest token is not a board token
    g = anon.get(f"/public/guest/{guest['token']}").json()
    assert g["title"] == "Drive trips" and "owner" not in g and g["shared_with"] == "OEM tech"
    assert anon.post(f"/public/guest/{guest['token']}/comments", json={"text": "Check the encoder cable"}).status_code == 201
    assert anon.get(f"/public/guest/{guest['token']}").json()["comments"][-1]["by"] == "Guest (OEM tech)"
    assert anon.get("/public/guest/rlk_nope").status_code == 404
    # Revoke: the screen stops.
    assert boss.delete(f"/access-links/{board['id']}").status_code == 204
    assert anon.get(f"/public/board/{board['token']}").status_code == 404
