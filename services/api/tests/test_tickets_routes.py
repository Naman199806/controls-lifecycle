"""Tickets routes (brief 195): validation and mapping without a database; the real flow with RLS on a Postgres
(skips without STORE_TEST_DATABASE_URL; give each module a fresh database). The router is not registered in api.main
yet (lead-owned), so these tests mount it on their own app."""
from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import tickets as routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
NOW = datetime(2026, 12, 12, 9, tzinfo=timezone.utc)


def person(name="Maria Gomez", uid=None):
    return {"user_id": str(uid or uuid.uuid4()), "name": name}


# ---- without a database -----------------------------------------------------------------------------

def test_validation():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    plant, tid = uuid.uuid4(), uuid.uuid4()
    ok = {"title": "Capper torque fault", "your_name": "Erin", "owner": person()}
    assert c.post(f"/plants/{plant}/tickets", json={**ok, "title": ""}).status_code == 422
    assert c.post(f"/plants/{plant}/tickets", json={k: v for k, v in ok.items() if k != "owner"}).status_code == 422   # owner required
    assert c.post(f"/plants/{plant}/tickets", json={**ok, "owner": {"user_id": str(uuid.uuid4()), "name": ""}}).status_code == 422
    assert c.post(f"/plants/{plant}/tickets", json={**ok, "kind": "poem"}).status_code == 422
    assert c.post(f"/plants/{plant}/tickets", json={**ok, "priority": "whenever"}).status_code == 422
    assert c.post(f"/plants/{plant}/tickets", json={**ok, "source": {"kind": "stop", "href": "//evil.example"}}).status_code == 422
    assert c.post(f"/plants/{plant}/tickets", json={**ok, "labels": ["x"] * 13}).status_code == 422
    assert c.post(f"/tickets/{tid}/status", json={"your_name": "E", "status": "finished"}).status_code == 422
    assert c.post(f"/tickets/{tid}/status", json={"your_name": "E", "status": "waiting", "wait_reason": "weather"}).status_code == 422
    assert c.post(f"/tickets/{tid}/comments", json={"your_name": "E", "text": "x" * 4001}).status_code == 422
    assert c.post(f"/tickets/{tid}/links", json={"your_name": "E", "kind": "loves", "target": "ticket", "ref": "1", "label": "x"}).status_code == 422
    assert c.post(f"/tickets/{tid}/attachments", json={"your_name": "E", "name": "a.png", "mime": "image/png", "size_bytes": 0, "storage_key": "k"}).status_code == 422
    assert c.put(f"/tickets/{tid}/owner", json={"your_name": "E"}).status_code == 422
    assert c.get(f"/plants/{plant}/tickets", params={"limit": 0}).status_code == 422
    assert c.get(f"/plants/{plant}/tickets", params={"tab": "later"}).status_code == 422
    who.current = principal(scopes=READ)
    assert c.post(f"/plants/{plant}/tickets", json=ok).status_code == 403
    assert c.post(f"/tickets/{tid}/comments", json={"your_name": "E", "text": "hi"}).status_code == 403


def test_mapping_is_pure_and_numbers_read_as_hash():
    uid = uuid.uuid4()
    row = dict(id=uuid.uuid4(), plant_id=uuid.uuid4(), number=1042, title="t", description="", kind="work_order", status="waiting",
               priority="high", team="Controls", labels=["pm"], line_id=None, machine_id=None, due_on=date(2026, 12, 20), restricted=False,
               wait_reason="parts", close_reason=None, duplicate_of=None, source={"kind": "manual"}, fault_code=None, stop_minutes=None,
               cause=None, cause_source=None, parts_note="", project_id=None, created_by_name="E", created_at=NOW, updated_at=NOW,
               comment_count=2, attachment_count=1, owner_id=uid, owner_name="Dev", assignees=[{"user_id": uid, "name": "Dev"}])
    out = routes.ticket_out(row)
    assert out.code == "#1042" and out.owner.name == "Dev" and out.assignees[0].name == "Dev" and out.wait_reason == "parts"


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
        if raw.execute("select to_regclass('public.ticket')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0074_tickets.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def world(engine, monkeypatch):
    """Tenant A: an owner (admin), a plain member, a worker; tenant B: one owner. One plant in A."""
    from store import plants, tenant_session
    from v3_harness import make_client

    users: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        for key, role, tkey in (("boss", "owner", "a"), ("member", "member", "a"), ("worker", "member", "a"), ("other", "owner", "b")):
            if tkey not in users:
                users[tkey] = (str(conn.execute(text("insert into tenant (name) values (:n) returning id"),
                                                 {"n": f"Tickets {tkey} {uuid.uuid4().hex[:6]}"}).scalar_one()), "")
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": users[tkey][0], "u": uid, "r": role})
            users[key] = (users[tkey][0], str(uid))
    with tenant_session(engine, *users["boss"]) as s:
        plant = plants.create(s, "Plant 1").id
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)

    def as_(key, scopes=WRITE):
        from v3_harness import principal
        who.current = principal(tenant=users[key][0], user=users[key][1], scopes=scopes)
        return c

    return as_, users, str(plant), engine


def make(c, plant, users, title="Capper torque fault", **extra):
    body = {"title": title, "your_name": "Boss", "owner": person("Boss", users["boss"][1]), "auto_route": False, **extra}
    r = c.post(f"/plants/{plant}/tickets", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_numbers_per_plant_owner_and_creation(world):
    as_, users, plant, engine = world
    c = as_("boss")
    a, b = make(c, plant, users), make(c, plant, users, "Second")
    assert (a["code"], b["code"]) == ("#1001", "#1002")
    assert a["status"] == "new" and a["owner"]["name"] == "Boss" and a["assignees"] == []
    assert [e["text"] for e in a["events"]] == ["Created"] and [f["name"] for f in a["followers"]] == ["Boss"]
    worker = person("Wes Worker", users["worker"][1])
    m = make(c, plant, users, "Assigned at birth", assignees=[worker], source={"kind": "stop", "id": "inc-1", "label": "Stop on Capper", "href": "/incidents/inc-1"},
             fault_code="E-101", stop_minutes=45, cause="Worn cable", labels=["Safety", "safety", "PM"])
    assert m["status"] == "todo" and m["labels"] == ["safety", "pm"] and m["events"][0]["text"] == "Created from Stop on Capper"
    assert {f["name"] for f in m["followers"]} == {"Boss", "Wes Worker"}
    # a second plant counts on its own
    from store import plants, tenant_session
    with tenant_session(engine, *users["boss"]) as s:
        p2 = str(plants.create(s, "Plant 2").id)
    assert make(c, p2, users)["code"] == "#1001"
    # No title, or an owner without a name: refused by the store too (not only by the schema).
    from store import tickets
    with tenant_session(engine, *users["boss"]) as s:
        with pytest.raises(Exception, match="needs an owner"):
            tickets.create(s, uuid.UUID(plant), title="x", by=(uuid.UUID(users["boss"][1]), "Boss"), owner=None)


def test_assignment_moves_new_and_todo_and_the_owner_is_never_empty(world):
    as_, users, plant, _ = world
    c = as_("boss")
    t = make(c, plant, users)
    w1, w2 = person("Wes", users["worker"][1]), person("Mia", users["member"][1])
    r = c.put(f"/tickets/{t['id']}/assignees", json={"your_name": "Boss", "assignees": [w1, w2]}).json()
    assert r["status"] == "todo" and len(r["assignees"]) == 2 and r["events"][-1]["text"] == "Assigned to Wes, Mia (New → To do)"
    r = c.put(f"/tickets/{t['id']}/assignees", json={"your_name": "Boss", "assignees": []}).json()
    assert r["status"] == "new" and r["assignees"] == []
    r = c.put(f"/tickets/{t['id']}/owner", json={"your_name": "Boss", "owner": w1}).json()
    assert r["owner"]["name"] == "Wes" and r["events"][-1]["text"] == "Owner is now Wes"


def test_status_rules(world):
    as_, users, plant, _ = world
    c = as_("boss")
    t = make(c, plant, users)
    other = make(c, plant, users, "Original")
    post = lambda **b: c.post(f"/tickets/{t['id']}/status", json={"your_name": "Boss", **b})
    r = post(status="waiting")
    assert r.status_code == 422 and "waiting for" in r.json()["detail"]
    w = post(status="waiting", wait_reason="vendor").json()
    assert w["status"] == "waiting" and w["wait_reason"] == "vendor" and w["events"][-1]["body"] == "Waiting for vendor"
    assert post(status="verified").status_code == 409
    assert post(status="done", close_reason="duplicate").status_code == 422
    assert post(status="done", close_reason="duplicate", duplicate_of=t["id"]).status_code == 422
    d = post(status="done", close_reason="duplicate", duplicate_of=other["id"]).json()
    assert d["status"] == "done" and d["duplicate_of"] == other["id"] and d["wait_reason"] is None and d["events"][-1]["text"].endswith("→ Done")
    v = post(status="verified").json()
    assert v["status"] == "verified" and v["close_reason"] == "duplicate"
    re = post(status="in_progress").json()
    assert re["close_reason"] is None and re["duplicate_of"] is None
    assert post(status="done").json()["close_reason"] == "fixed"     # Done is "fixed" unless said otherwise
    listing = c.get(f"/plants/{plant}/tickets").json()
    assert (listing["open"], listing["closed"]) == (1, 1)


def test_comments_edit_delete_strike_and_following(world):
    as_, users, plant, engine = world
    boss = as_("boss")
    t = make(boss, plant, users)
    worker = as_("worker")           # one client: as_() switches who it acts as, so call it again before each request
    people = [person("Boss", users["boss"][1]), person("Wes", users["worker"][1])]
    r = worker.post(f"/tickets/{t['id']}/comments", json={"your_name": "Wes", "text": "**Checked** it, @Boss take a look", "people": people})
    assert r.status_code == 201
    cid = r.json()["events"][-1]["id"]
    assert {f["name"] for f in r.json()["followers"]} == {"Boss", "Wes"}
    # the owner was told; the commenter was not
    assert [n["text"] for n in as_("boss").get("/ticket-notices", params={"unread": True}).json()] == ["Wes commented"]
    assert as_("worker").get("/ticket-notices").json() == []
    as_("boss").post("/ticket-notices/read", json={"ticket_id": t["id"]})
    assert as_("boss").get("/ticket-notices", params={"unread": True}).json() == []
    # edit: only the author; shows edited
    assert as_("boss").patch(f"/ticket-comments/{cid}", json={"text": "mine now"}).status_code == 409
    e = as_("worker").patch(f"/ticket-comments/{cid}", json={"text": "Checked it, all good"}).json()
    ev = e["events"][-1]
    assert ev["body"] == "Checked it, all good" and ev["edited_at"] is not None
    assert as_("boss").delete(f"/ticket-comments/{cid}").status_code == 409
    # inside 15 minutes: gone
    gone = as_("worker").delete(f"/ticket-comments/{cid}").json()
    assert all(x["id"] != cid for x in gone["events"])
    # after 15 minutes: struck through, text kept, not editable
    kept = as_("worker").post(f"/tickets/{t['id']}/comments", json={"your_name": "Wes", "text": "Oil on the housing"}).json()["events"][-1]["id"]
    with engine.begin() as conn:
        conn.execute(text("update ticket_event set at = now() - interval '40 minutes' where id = :i"), {"i": kept})
    s = as_("worker").delete(f"/ticket-comments/{kept}").json()
    struck = next(x for x in s["events"] if x["id"] == kept)
    assert struck["struck_at"] is not None and struck["body"] == "Oil on the housing"
    assert as_("worker").patch(f"/ticket-comments/{kept}", json={"text": "rewrite"}).status_code == 409
    assert as_("worker").post(f"/tickets/{t['id']}/comments", json={"your_name": "Wes", "text": "   "}).status_code == 422
    # unfollow
    f = as_("worker").put(f"/tickets/{t['id']}/following", json={"your_name": "Wes", "follow": False}).json()
    assert [x["name"] for x in f["followers"]] == ["Boss"]


def test_restricted_tickets_are_hidden_from_everyone_but_owner_assignees_and_admins(world):
    as_, users, plant, engine = world
    boss = as_("boss")
    worker_p = person("Wes", users["worker"][1])
    restricted = make(boss, plant, users, "Safety incident", restricted=True, assignees=[worker_p])
    open_one = make(boss, plant, users, "Open to all")
    # a plain member of the same tenant: not owner, not assignee, not admin
    m = as_("member")
    assert m.get(f"/tickets/{restricted['id']}").status_code == 404
    assert m.get(f"/tickets/{open_one['id']}").status_code == 200
    ids = {t["id"] for t in m.get(f"/plants/{plant}/tickets").json()["items"]}
    assert open_one["id"] in ids and restricted["id"] not in ids
    assert m.post(f"/tickets/{restricted['id']}/comments", json={"your_name": "Mia", "text": "peek"}).status_code == 404
    # the child rows are as hidden as the ticket
    from store import tenant_session
    with tenant_session(engine, *users["member"]) as s:
        assert s.conn.execute(text("select count(*) from ticket_event where ticket_id = :i"), {"i": restricted["id"]}).scalar_one() == 0
        assert s.conn.execute(text("select count(*) from ticket_assignee where ticket_id = :i"), {"i": restricted["id"]}).scalar_one() == 0
    # the assignee and the admin/owner see it; so does an owner of the ticket who is a plain member
    assert as_("worker").get(f"/tickets/{restricted['id']}").status_code == 200
    assert as_("boss").get(f"/tickets/{restricted['id']}").status_code == 200
    own = make(as_("boss"), plant, users, "Mia's", owner=person("Mia", users["member"][1]), restricted=True)
    assert as_("member").get(f"/tickets/{own['id']}").status_code == 200
    # un-restrict: everyone sees it
    assert as_("boss").patch(f"/tickets/{restricted['id']}", json={"your_name": "Boss", "restricted": False}).status_code == 200
    assert as_("member").get(f"/tickets/{restricted['id']}").status_code == 200


def test_other_tenant_sees_nothing(world):
    as_, users, plant, _ = world
    t = make(as_("boss"), plant, users)
    o = as_("other")
    assert o.get(f"/tickets/{t['id']}").status_code == 404
    assert o.get(f"/plants/{plant}/tickets").json()["items"] == []
    assert o.post(f"/tickets/{t['id']}/comments", json={"your_name": "X", "text": "hi"}).status_code == 404


def test_links_attachments_and_the_25_mb_limit(world):
    as_, users, plant, _ = world
    c = as_("boss")
    a, b = make(c, plant, users, "A"), make(c, plant, users, "B")
    r = c.post(f"/tickets/{a['id']}/links", json={"your_name": "Boss", "kind": "blocks", "target": "ticket", "ref": b["id"], "label": f"{b['code']} B", "href": f"/tickets/{b['id']}"})
    assert r.status_code == 201 and r.json()["links"][0]["kind"] == "blocks"
    assert c.post(f"/tickets/{a['id']}/links", json={"your_name": "Boss", "kind": "related", "target": "ticket", "ref": a["id"], "label": "me"}).status_code == 422
    link_id = r.json()["links"][0]["id"]
    assert c.delete(f"/tickets/{a['id']}/links/{link_id}", params={"your_name": "Boss"}).json()["links"] == []
    key = f"tickets/{users['boss'][0]}/{a['id']}/{uuid.uuid4()}"
    att = {"your_name": "Boss", "name": "jam.jpg", "mime": "image/jpeg", "size_bytes": 2_000_000, "storage_key": key, "preview_key": key + ".phone"}
    ok = c.post(f"/tickets/{a['id']}/attachments", json=att)
    assert ok.status_code == 201
    assert ok.json()["attachments"][0]["has_preview"] is True and ok.json()["attachment_count"] == 1
    big = c.post(f"/tickets/{a['id']}/attachments", json={**att, "size_bytes": 26 * 1024 * 1024})
    assert big.status_code == 422 and "over 25 MB" in big.json()["detail"]
    assert c.post(f"/tickets/{a['id']}/attachments", json={**att, "storage_key": "tickets/someone-else/x"}).status_code == 422
    # a comment can carry the file it was sent with
    r = c.post(f"/tickets/{a['id']}/comments", json={"your_name": "Boss", "text": "", "attachment_ids": [ok.json()["attachments"][0]["id"]]})
    assert r.status_code == 201 and r.json()["attachments"][0]["event_id"] == r.json()["events"][-1]["id"]


def test_list_filters_search_pagination_and_counts(world):
    as_, users, plant, _ = world
    c = as_("boss")
    worker = person("Wes", users["worker"][1])
    for i in range(5):
        make(c, plant, users, f"Ticket {i}", kind="quality_hold" if i == 0 else "work_order", priority="urgent" if i == 1 else "normal",
             assignees=[worker] if i == 2 else [], labels=["safety"] if i == 3 else [], due_on="2026-12-01" if i == 4 else None, team="Quality" if i == 0 else "")
    page = c.get(f"/plants/{plant}/tickets", params={"limit": 2}).json()
    assert [t["code"] for t in page["items"]] == ["#1005", "#1004"] and page["next_cursor"]
    nxt = c.get(f"/plants/{plant}/tickets", params={"limit": 2, "cursor": page["next_cursor"]}).json()
    assert [t["code"] for t in nxt["items"]] == ["#1003", "#1002"]
    get = lambda **p: [t["code"] for t in c.get(f"/plants/{plant}/tickets", params=p).json()["items"]]
    assert get(kind="quality_hold") == ["#1001"] and get(priority="urgent") == ["#1002"] and get(label="Safety") == ["#1004"]
    assert get(assignee_id=users["worker"][1]) == ["#1003"] and get(team="Quality") == ["#1001"]
    assert get(overdue_on="2026-12-10") == ["#1005"] and get(q="#1002") == ["#1002"] and get(q="1002") == ["#1002"] and get(q="ticket 3") == ["#1004"]
    assert get(following=True) == ["#1005", "#1004", "#1003", "#1002", "#1001"]       # the owner follows what they own
    assert c.get(f"/plants/{plant}/tickets", params={"cursor": "junk"}).status_code == 400
    assert c.patch(f"/tickets/{uuid.uuid4()}", json={"your_name": "Boss", "title": "x"}).status_code == 404


def test_patch_fields_record_who_and_what(world):
    as_, users, plant, _ = world
    c = as_("boss")
    t = make(c, plant, users)
    r = c.patch(f"/tickets/{t['id']}", json={"your_name": "Boss", "priority": "urgent", "team": "Controls", "labels": ["PM", "pm"], "due_on": "2026-12-20", "restricted": True}).json()
    texts = [e["text"] for e in r["events"]]
    assert "Priority set to urgent" in texts and "Team set to Controls" in texts and "Labels: pm" in texts and "Due date set to 2026-12-20" in texts
    assert any(x.startswith("Marked Restricted") for x in texts)
    same = c.patch(f"/tickets/{t['id']}", json={"your_name": "Boss", "priority": "urgent"}).json()
    assert len(same["events"]) == len(r["events"])             # no change, no empty history line
    assert c.patch(f"/tickets/{t['id']}", json={"your_name": "Boss", "clear_due": True}).json()["due_on"] is None
    assert c.patch(f"/tickets/{t['id']}", json={"your_name": "Boss", "title": "  "}).status_code == 422
