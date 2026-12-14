"""E2E (brief 203): two people in one plant see the same ticket on the server.

Maria (admin) makes a ticket from a stop; the server routes it. Wes (member, another browser) sees it, comments and sends a
photo; Maria sees both and opens the photo through a short-lived link; Wes removes the photo (hidden, kept for audit). A
restricted ticket is a 404 for Wes. Nobody accepts an urgent ticket: the worker's escalation job moves it up once and a
second run changes nothing. The shift board and a guest link work without login, a revoked link stops at once, and an
expired guest link is refused. Another tenant sees none of it.

Real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).
Read-only toward plant systems.
"""
from __future__ import annotations

import io
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "worker" / "src"))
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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_two_people_one_plant_one_ticket(engine, monkeypatch, tmp_path):
    from jobqueue import LocalDocumentStore, configure_documents
    from PIL import Image
    from store import lines, machines, plants, routing as store_routing, tenant_session
    from v3_harness import make_client, principal

    from api.routes import routing, ticket_files, tickets
    from worker.jobs_escalation import escalate_all

    monkeypatch.setenv("FILE_LINK_SECRET", "e2e-link-secret")
    configure_documents(LocalDocumentStore(tmp_path / "docs"))
    people: dict[str, str] = {}
    with engine.begin() as conn:
        tenant = str(conn.execute(text("insert into tenant (name) values ('E2E on server') returning id")).scalar_one())
        other_tenant = str(conn.execute(text("insert into tenant (name) values ('E2E other') returning id")).scalar_one())
        for key, role, t in (("maria", "owner", tenant), ("wes", "member", tenant), ("lena", "member", tenant), ("zed", "owner", other_tenant)):
            uid = str(uuid.uuid4())
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": t, "u": uid, "r": role})
            people[key] = uid
    with tenant_session(engine, tenant, people["maria"]) as s:
        plant = str(plants.create(s, "Plant 1").id)
        machine = str(machines.create(s, lines.create(s, plant, "Line 1").id, "Filler").id)
        cfg = store_routing.config(s, plant)
        controls = next(t for t in cfg["teams"] if t["name"] == "Controls")
        store_routing.save_team(s, plant, name="Controls", team_id=controls["id"], lead=(uuid.UUID(people["lena"]), "Lena Lead"), members=[(uuid.UUID(people["lena"]), "Lena Lead")])
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routing, "get_engine", lambda: engine)
    c, who = make_client(tickets.router, ticket_files.router, ticket_files.public_router, routing.router, routing.public_router)

    def as_(key, tenant_id=tenant):
        who.current = principal(tenant=tenant_id, user=people[key], scopes=WRITE)
        return c

    me = lambda key, name: {"user_id": people[key], "name": name}

    # Maria makes an urgent ticket from a stop. The server routes it and keeps the reason.
    made = as_("maria").post(f"/plants/{plant}/tickets", json={
        "title": "Servo fault stops the filler", "your_name": "Maria", "owner": me("maria", "Maria Gomez"), "kind": "controls_check", "priority": "urgent",
        "machine_id": machine, "fault_code": "F-401", "source": {"kind": "stop", "id": "s1", "label": "Stop 7", "href": "/stops/s1"}})
    assert made.status_code == 201, made.text
    tid = made.json()["id"]
    assert made.json()["team"] == "Controls" and "Controls" in made.json()["routing"]["reason"]

    # Wes, in another browser, sees the same ticket in the list and on its page, and comments.
    assert [t["id"] for t in as_("wes").get(f"/plants/{plant}/tickets").json()["items"]] == [tid]
    r = as_("wes").post(f"/tickets/{tid}/comments", json={"your_name": "Wes", "text": "Belt looks loose, checking the drive", "people": [me("maria", "Maria Gomez")]})
    assert r.status_code == 201
    # ... and sends a photo (a big one: the server keeps the original and makes a phone-size copy).
    buf = io.BytesIO()
    Image.new("RGB", (3200, 2400), (20, 90, 200)).save(buf, "PNG")
    original = buf.getvalue()
    up = as_("wes").post(f"/tickets/{tid}/files", params={"name": "drive.png", "your_name": "Wes", "upload_id": "wes-photo-0001"}, content=original, headers={"content-type": "image/png"})
    assert up.status_code == 201 and up.json()["attachments"][0]["has_preview"] is True

    # Maria sees the comment, the photo and the notice; opens the photo through a short-lived link.
    seen = as_("maria").get(f"/tickets/{tid}").json()
    assert any(e["body"] == "Belt looks loose, checking the drive" and e["by_name"] == "Wes" for e in seen["events"])
    assert [a["name"] for a in seen["attachments"]] == ["drive.png"] and seen["attachment_count"] == 1
    assert [n["text"] for n in as_("maria").get("/ticket-notices", params={"unread": True}).json()][0] == "Wes commented"
    link = as_("maria").get(f"/ticket-attachments/{seen['attachments'][0]['id']}/link").json()
    assert c.get(link["url"]).content == original
    # Wes removes his photo: hidden, kept for audit, not downloadable.
    gone = as_("wes").delete(f"/ticket-attachments/{seen['attachments'][0]['id']}", params={"your_name": "Wes"}).json()
    assert gone["attachments"] == []
    assert as_("maria").get(f"/ticket-attachments/{seen['attachments'][0]['id']}/link").status_code == 404
    with engine.begin() as conn:
        assert conn.execute(text("select count(*) from ticket_attachment where ticket_id = :t and hidden_at is not null"), {"t": tid}).scalar_one() == 1

    # A restricted ticket is a 404 for Wes (a test of the server, not of the screen).
    hidden = as_("maria").post(f"/plants/{plant}/tickets", json={"title": "HR matter", "your_name": "Maria", "owner": me("maria", "Maria Gomez"), "restricted": True, "auto_route": False}).json()
    assert as_("wes").get(f"/tickets/{hidden['id']}").status_code == 404
    assert [t["id"] for t in as_("wes").get(f"/plants/{plant}/tickets").json()["items"]] == [tid]

    # Nobody accepts the urgent ticket. The worker escalates it once; running again changes nothing.
    now = datetime.now(timezone.utc) + timedelta(minutes=45)
    assert escalate_all(engine, now=now)["escalated"] == 1
    after = as_("maria").get(f"/tickets/{tid}").json()
    assert any(e["text"].startswith("Not accepted in 30 minutes") and e["by_id"] is None for e in after["events"])
    assert after["routing"]["escalation_level"] == 1
    count = len(after["events"])
    assert escalate_all(engine, now=now)["escalated"] == 0
    assert len(as_("maria").get(f"/tickets/{tid}").json()["events"]) == count

    # The shift board and a guest link need no login; a restricted ticket never shows on the board.
    board = as_("maria").post(f"/plants/{plant}/access-links", json={"your_name": "Maria", "kind": "board"}).json()
    seen_board = c.get(f"/public/board/{board['token']}").json()["items"]
    assert [i["title"] for i in seen_board] == ["Servo fault stops the filler"]
    guest = as_("maria").post(f"/plants/{plant}/access-links", json={"your_name": "Maria", "kind": "guest", "ticket_id": tid, "label": "OEM tech", "days": 3}).json()
    assert c.post(f"/public/guest/{guest['token']}/comments", json={"text": "Replace the drive belt, part 4471"}).status_code == 201
    assert any(x["by"] == "Guest (OEM tech)" for x in c.get(f"/public/guest/{guest['token']}").json()["comments"])
    # Revoke works at once; an expired guest link is refused by the server.
    assert as_("maria").delete(f"/access-links/{board['id']}").status_code == 204
    assert c.get(f"/public/board/{board['token']}").status_code == 404
    with engine.begin() as conn:
        conn.execute(text("update access_link set expires_at = now() - interval '1 minute' where id = :i"), {"i": guest["id"]})
    assert c.get(f"/public/guest/{guest['token']}").status_code == 404
    assert c.post(f"/public/guest/{guest['token']}/comments", json={"text": "late"}).status_code == 404

    # Another company sees none of it.
    assert as_("zed", other_tenant).get(f"/tickets/{tid}").status_code == 404
    assert as_("zed", other_tenant).get(f"/ticket-attachments/{seen['attachments'][0]['id']}/link").status_code == 404
    configure_documents(None)
