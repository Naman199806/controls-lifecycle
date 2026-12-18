"""E2E (brief 195): plant -> line -> machine -> a stop becomes a ticket -> comment with a photo -> assigned -> done ->
verified, on a real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL).

Read-only toward plant systems: a ticket is Racklore's own record; nothing is written to a PLC, MES or CMMS.
The tickets router is mounted here until api.main registers it (lead-owned).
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
        if raw.execute("select to_regclass('public.ticket')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0074_tickets.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_stop_to_verified_ticket_with_a_photo(engine, monkeypatch):
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import tickets

    people: dict[str, str] = {}
    with engine.begin() as conn:
        tenant = str(conn.execute(text("insert into tenant (name) values ('E2E tickets') returning id")).scalar_one())
        for key, role in (("lead", "owner"), ("tech", "member"), ("visitor", "member")):
            uid = str(uuid.uuid4())
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tenant, "u": uid, "r": role})
            people[key] = uid
    with tenant_session(engine, tenant, people["lead"]) as s:
        plant = plants.create(s, "Plant 1").id
        line = lines.create(s, plant, "Filler 2").id
        machine = machines.create(s, line, "Capper").id
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(tickets.router)
    as_ = lambda key: setattr(who, "current", principal(tenant=tenant, user=people[key], scopes=WRITE))
    me = lambda key, name: {"user_id": people[key], "name": name}

    # A stop on the capper becomes a ticket: prefilled, linked back, owned by the machine's owner (the lead).
    as_("lead")
    made = c.post(f"/plants/{plant}/tickets", json={
        "title": "Capper torque fault", "your_name": "Lead", "owner": me("lead", "Lead"), "kind": "work_order",
        "line_id": str(line), "machine_id": str(machine), "priority": "high", "fault_code": "E-101", "stop_minutes": 45,
        "source": {"kind": "stop", "id": "inc-42", "label": "Stop on Capper · E-101", "href": "/incidents/inc-42"}})
    assert made.status_code == 201, made.text
    t = made.json()
    assert t["code"] == "#1001" and t["status"] == "new" and t["owner"]["name"] == "Lead"
    assert t["events"][0]["text"] == "Created from Stop on Capper · E-101"

    # Everyone on the plant can open it and read it; the machine page counts it.
    as_("visitor")
    assert c.get(f"/tickets/{t['id']}").status_code == 200
    assert [x["code"] for x in c.get(f"/plants/{plant}/tickets", params={"machine_id": str(machine), "tab": "open"}).json()["items"]] == ["#1001"]

    # The tech comments with a photo (the file is already in object storage under the tenant's prefix).
    as_("tech")
    key = f"tickets/{tenant}/{t['id']}/{uuid.uuid4()}"
    photo = c.post(f"/tickets/{t['id']}/attachments", json={"your_name": "Tech", "name": "capper.jpg", "mime": "image/jpeg",
                                                            "size_bytes": 1_500_000, "storage_key": key, "preview_key": key + ".phone"}).json()
    att = photo["attachments"][0]["id"]
    commented = c.post(f"/tickets/{t['id']}/comments", json={"your_name": "Tech", "text": "Cable is frayed at the connector",
                                                             "attachment_ids": [att]}).json()
    assert commented["events"][-1]["attachment_ids"] == [att] and commented["comment_count"] == 1

    # Assigned, worked, done, verified. Every step is on the timeline with who did it.
    as_("lead")
    assigned = c.put(f"/tickets/{t['id']}/assignees", json={"your_name": "Lead", "assignees": [me("tech", "Tech")]}).json()
    assert assigned["status"] == "todo"
    assert c.post(f"/tickets/{t['id']}/status", json={"your_name": "Lead", "status": "verified"}).status_code == 409   # not done yet
    as_("tech")
    assert c.post(f"/tickets/{t['id']}/status", json={"your_name": "Tech", "status": "in_progress"}).status_code == 200
    done = c.post(f"/tickets/{t['id']}/status", json={"your_name": "Tech", "status": "done"}).json()
    assert done["close_reason"] == "fixed"
    as_("lead")
    verified = c.post(f"/tickets/{t['id']}/status", json={"your_name": "Lead", "status": "verified"}).json()
    assert verified["status"] == "verified"
    assert [e["text"] for e in verified["events"] if e["kind"] == "status"] == [
        "Status: To do → In progress", "Status: In progress → Done", "Status: Done → Verified"]
    assert {e["by_name"] for e in verified["events"]} == {"Lead", "Tech"}

    # The lead was told about the tech's comment and status changes; the tech was not told about their own.
    assert len(c.get("/ticket-notices", params={"unread": True}).json()) >= 2
    as_("tech")
    assert all("Tech" not in n["text"] for n in c.get("/ticket-notices").json())
    as_("lead")
    closed = c.get(f"/plants/{plant}/tickets", params={"tab": "closed"}).json()
    assert [x["code"] for x in closed["items"]] == ["#1001"] and (closed["open"], closed["closed"]) == (0, 1)


def test_close_and_reopen_are_undone_on_the_server(engine, monkeypatch):
    """Brief 254: the web's 10-second Undo on a ticket posts the status it had before. Close then Undo puts it back
    (and clears the close reason); reopen then Undo closes it again; every step is on the timeline."""
    from store import lines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import tickets

    with engine.begin() as conn:
        tenant = str(conn.execute(text("insert into tenant (name) values ('E2E undo tickets') returning id")).scalar_one())
        user = str(uuid.uuid4())
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": user})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": tenant, "u": user})
    with tenant_session(engine, tenant, user) as s:
        plant = plants.create(s, "Plant U").id
        line = lines.create(s, plant, "Line U").id
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(tickets.router)
    who.current = principal(tenant=tenant, user=user, scopes=WRITE)

    t = c.post(f"/plants/{plant}/tickets", json={"title": "Guard door sensor", "your_name": "Lead", "owner": {"user_id": user, "name": "Lead"},
                                                 "kind": "work_order", "line_id": str(line)}).json()
    status = lambda s_: c.post(f"/tickets/{t['id']}/status", json={"your_name": "Lead", "status": s_})
    assert status("in_progress").status_code == 200
    closed = status("done").json()
    assert closed["status"] == "done"
    undone = status("in_progress").json()                       # Undo of Close
    assert undone["status"] == "in_progress" and not undone.get("close_reason")
    assert status("done").json()["status"] == "done"
    assert status("in_progress").json()["status"] == "in_progress"   # Reopen
    assert status("done").json()["status"] == "done"                 # Undo of Reopen
    assert [e["text"] for e in c.get(f"/tickets/{t['id']}").json()["events"] if e["kind"] == "status"] == [
        "Status: New → In progress", "Status: In progress → Done", "Status: Done → In progress",
        "Status: In progress → Done", "Status: Done → In progress", "Status: In progress → Done"]
