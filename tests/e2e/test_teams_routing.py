"""E2E (brief 200): a servo fault stops the filler -> a Controls item routed to the machine owner on shift -> accepted ->
sent to Quality for sign-off (it cannot close meanwhile) -> Quality releases it -> it returns to Controls -> closed.
Then a shift-board link and a guest link work without login and stop when revoked.

Real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).
Read-only toward plant systems. The routing router is mounted here until api.main registers it (lead-owned).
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
WRITE = frozenset({"plant:read", "plant:write"})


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
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0200_teams_routing.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_servo_fault_to_controls_to_quality_to_released(engine, monkeypatch):
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import routing, tickets

    people: dict[str, str] = {}
    with engine.begin() as conn:
        tenant = str(conn.execute(text("insert into tenant (name) values ('E2E routing') returning id")).scalar_one())
        for key, role in (("boss", "owner"), ("ravi", "member"), ("lena", "member")):
            uid = str(uuid.uuid4())
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tenant, "u": uid, "r": role})
            people[key] = uid
    with tenant_session(engine, tenant, people["boss"]) as s:
        plant = str(plants.create(s, "Plant 1").id)
        machine = str(machines.create(s, lines.create(s, plant, "Line 1").id, "Filler").id)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routing, "get_engine", lambda: engine)
    c, who = make_client(routing.router, tickets.router, routing.public_router)

    def as_(key):
        who.current = principal(tenant=tenant, user=people[key], scopes=WRITE)
        return c

    p = lambda key, name: {"user_id": people[key], "name": name}

    # Setup by the admin: Controls and Quality teams, Ravi owns the filler.
    boss = as_("boss")
    teams = {t["name"]: t for t in boss.get(f"/plants/{plant}/routing").json()["teams"]}
    boss.put(f"/plants/{plant}/teams/{teams['Controls']['id']}", json={"name": "Controls", "lead": p("boss", "Erin"), "members": [p("ravi", "Ravi Menon")]})
    boss.put(f"/plants/{plant}/teams/{teams['Quality']['id']}", json={"name": "Quality", "members": [p("lena", "Lena Fischer")]})
    assert boss.put(f"/plants/{plant}/routing/owners", json={"machine_id": machine, "team_id": teams["Controls"]["id"], "owner": p("ravi", "Ravi Menon")}).status_code == 204

    # The servo fault stop becomes a ticket and is routed by the fixed rules.
    t = boss.post(f"/plants/{plant}/tickets", json={"title": "Servo fault stops the filler", "your_name": "Erin", "owner": p("boss", "Erin"), "priority": "urgent",
                                                    "fault_code": "F-412", "machine_id": machine, "source": {"kind": "stop", "id": "inc-9", "label": "Stop on Filler"}}).json()
    routed = boss.post(f"/tickets/{t['id']}/route", json={"your_name": "Erin"}).json()
    assert routed["team"] == "Controls" and routed["assignees"][0]["name"] == "Ravi Menon"
    assert "servo fault" in routed["routing"]["reason"].lower() and "Ravi" in routed["routing"]["reason"]

    # Accepted by Ravi, then sent to Quality for sign-off with a note.
    assert as_("ravi").post(f"/tickets/{t['id']}/take", json={"your_name": "Ravi Menon"}).json()["routing"]["accepted_by"][1] == "Ravi Menon"
    ho = as_("ravi").post(f"/tickets/{t['id']}/hand-off", json={"your_name": "Ravi Menon", "team_id": teams["Quality"]["id"], "mode": "signoff",
                                                                "label": "Quality release after the servo swap", "note": "Drive replaced, 12 parts run"}).json()
    assert ho["team"] == "Quality" and any("Needs Quality sign-off" in e["text"] for e in ho["events"])

    # It cannot close while the sign-off is open.
    blocked = as_("boss").post(f"/tickets/{t['id']}/status", json={"your_name": "Erin", "status": "done"})
    assert blocked.status_code == 409, blocked.text
    assert "cannot close until Quality signs off" in blocked.json()["error"]["message"], blocked.text

    # Quality releases it; it is back with Controls, and now closes.
    from store import routing as store_routing
    with tenant_session(engine, tenant, people["boss"]) as s:
        so = store_routing.open_signoffs(s, uuid.UUID(t["id"]))[0]["id"]
    back = as_("lena").post(f"/ticket-signoffs/{so}/release", json={"your_name": "Lena Fischer"}).json()
    assert back["team"] == "Controls"
    done = as_("boss").post(f"/tickets/{t['id']}/status", json={"your_name": "Erin", "status": "done"})
    assert done.status_code == 200 and done.json()["status"] == "done"
    texts = [e["text"] for e in done.json()["events"]]
    assert any("Released" in x for x in texts) and any("took it" in x for x in texts)

    # Outside the desk: a board link and a guest link need no login, and stop when revoked.
    t2 = boss.post(f"/plants/{plant}/tickets", json={"title": "Drive trips on nights", "your_name": "Erin", "owner": p("boss", "Erin"), "machine_id": machine}).json()
    board = boss.post(f"/plants/{plant}/access-links", json={"your_name": "Erin", "kind": "board"}).json()
    guest = boss.post(f"/plants/{plant}/access-links", json={"your_name": "Erin", "kind": "guest", "ticket_id": t2["id"], "label": "OEM tech", "days": 2}).json()
    assert [i["title"] for i in c.get(f"/public/board/{board['token']}").json()["items"]] == ["Drive trips on nights"]
    assert c.post(f"/public/guest/{guest['token']}/comments", json={"text": "Check the encoder cable"}).status_code == 201
    assert boss.delete(f"/access-links/{guest['id']}").status_code == 204
    assert c.get(f"/public/guest/{guest['token']}").status_code == 404
