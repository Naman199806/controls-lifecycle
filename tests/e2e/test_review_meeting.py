"""E2E (brief 241): the weekly review runs the meeting, on real Postgres with row-level security.

A line has a week of production, a jam, an overdue ticket, a project past its date and a line book change waiting for
approval. The owner opens the meeting: the agenda comes from fixed rules and each item says which. The owner reorders and
adds an item; people take notes, record attendance, a decision and an action (which becomes a ticket with an owner and
a due date in one step). The meeting closes, the summary goes out once through the notification pipeline. Next week the
agenda opens with that action; it is closed as done, late or dropped, with the reason kept. Department and plant reviews use
the same engine. Another tenant sees nothing. Read-only toward plant systems. Skips without STORE_TEST_DATABASE_URL.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
UTC = timezone.utc
TZ = "America/Chicago"
MONDAY = date(2026, 12, 7)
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
        if raw.execute("select to_regclass('public.review_meeting')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0241_review_meeting.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def u(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def test_the_meeting_from_agenda_to_follow_up(engine, monkeypatch):
    import store
    from api.routes import weekly_review as routes
    from api.routes import weekly_review_meeting as mt
    from store import tickets
    from v3_harness import make_client, principal

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "other", "boss", "ana", "stranger", "plant", "line", "machine", "page", "change", "project")}
    t, ln = ids["tenant"], ids["line"]
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for k in ("tenant", "other"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[k], n=k)
        for k, tk in (("boss", "tenant"), ("ana", "tenant"), ("stranger", "other")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=ids[tk], u=ids[k])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Lakeside')", p=ids["plant"], t=t)
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Line 2')", l=ln, t=t, p=ids["plant"])
        x("insert into line_shift_calendar (line_id, tenant_id, tz, shifts) values (:l, :t, :tz, '[{\"name\":\"A\",\"start\":\"06:00\",\"end\":\"14:00\"}]')", l=ln, t=t, tz=TZ)
        x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'Filler', 5)", m=ids["machine"], t=t, l=ln)
        for w in range(2):
            for d in range(5):
                start = datetime.combine(MONDAY - timedelta(days=7 * w) + timedelta(days=d), datetime.min.time(), tzinfo=UTC) + timedelta(hours=13)
                x("insert into production_run (tenant_id, line_id, natural_key, shift, started_at, ended_at, good_count, scrap_count, ideal_cycle_seconds) "
                  "values (:t, :l, :k, 'A', :a, :b, :g, 50, 20)", t=t, l=ln, k=f"run-{w}-{d}", a=start, b=start + timedelta(hours=8), g=1000 if w else 800)
        stop = datetime.combine(MONDAY, datetime.min.time(), tzinfo=UTC) + timedelta(hours=15)
        x("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, planned) "
          "values (:t, :l, :m, 'stop-0', :a, :b, 'JAM', false)", t=t, l=ln, m=ids["machine"], a=stop, b=stop + timedelta(minutes=40))
        x("insert into project (id, tenant_id, line_id, title, kind, owner_name, status, due_date) values (:i, :t, :l, 'New infeed guard', 'improvement', 'Ana', 'in_progress', '2026-12-01')",
          i=ids["project"], t=t, l=ln)
        x("insert into book_page (id, tenant_id, plant_id, line_id, kind, title) values (:i, :t, :p, :l, 'line', 'Line 2')", i=ids["page"], t=t, p=ids["plant"], l=ln)
        x("insert into book_change (id, tenant_id, plant_id, ref, kind, page_id, section_type, status, title, requested_by_name) "
          "values (:i, :t, :p, 'BC-1', 'make_general', :pg, 'procedure', 'in_review', 'New changeover steps', 'Ana')", i=ids["change"], t=t, p=ids["plant"], pg=ids["page"])
    boss = (uuid.UUID(ids["boss"]), "Erin")
    with store.tenant_session(engine, t, ids["boss"]) as s:
        late = tickets.create(s, uuid.UUID(ids["plant"]), title="Check guard interlock", by=boss, owner=boss, line_id=uuid.UUID(ln), due_on=date(2026, 12, 1))
        tickets.create(s, uuid.UUID(ids["plant"]), title="Only 3 days late", by=boss, owner=boss, line_id=uuid.UUID(ln), due_on=date(2026, 12, 11))

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(mt, "tenant_db", __import__("api.db", fromlist=["tenant_db"]).tenant_db)
    clock = {"now": u(2026, 12, 14, 12, 0)}
    monkeypatch.setattr(mt, "_now", lambda: clock["now"])
    cl, who = make_client(mt.router)
    who.current = principal(tenant=t, user=ids["boss"], scopes=WRITE)

    # 1. the owner opens the meeting: an agenda from fixed rules, each item with its rule
    r = cl.post("/review-meetings", json={"scope_kind": "line", "scope_ref": ln, "week": "2026-12-08", "author_name": "Erin"})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["created"] and m["week_start"] == "2026-12-07" and m["scope_name"] == "Line 2" and m["is_owner"]
    kinds = [i["kind"] for i in m["items"]]
    assert kinds == ["kpis", "losses", "projects", "tickets", "book"], kinds
    assert all(i["rule"] for i in m["items"])
    by = {i["kind"]: i for i in m["items"]}
    assert by["losses"]["facts"][0]["key"] == "JAM" and by["losses"]["facts"][0]["minutes"] == 40
    assert [f["title"] for f in by["projects"]["facts"]] == ["New infeed guard"]
    assert [f["title"] for f in by["tickets"]["facts"]] == ["Check guard interlock"]      # 13 days late; the other is only 3
    assert [f["ref"] for f in by["book"]["facts"]] == ["BC-1"]
    assert "Last week's actions" in m["quiet"] and m["carried"] == []
    again = cl.post("/review-meetings", json={"scope_kind": "line", "scope_ref": ln, "week": "2026-12-08"}).json()
    assert again["id"] == m["id"] and not again["created"]                                   # a rebuild never overwrites

    mid = m["id"]
    # 2. the owner reorders and adds an item; somebody else cannot
    r = cl.put(f"/review-meetings/{mid}/order", json={"item_ids": [by["book"]["id"], by["tickets"]["id"]]})
    assert [i["kind"] for i in r.json()][:3] == ["book", "tickets", "kpis"]
    added = cl.post(f"/review-meetings/{mid}/items", json={"title": "Safety walk results", "planned_seconds": 300})
    assert added.status_code == 200 and added.json()["added_by_owner"] and added.json()["kind"] == "custom"
    who.current = principal(tenant=t, user=ids["ana"], scopes=WRITE)
    assert cl.post(f"/review-meetings/{mid}/items", json={"title": "Sneaky"}).status_code == 403
    assert cl.put(f"/review-meetings/{mid}/order", json={"item_ids": []}).status_code == 403
    # ... but anyone in the meeting takes notes and times an item
    ok = cl.patch(f"/review-meetings/{mid}/items/{by['losses']['id']}", json={"notes": "Jams on the infeed", "spent_seconds": 250})
    assert ok.status_code == 200 and ok.json()["notes"] == "Jams on the infeed"
    assert cl.patch(f"/review-meetings/{mid}/items/{by['losses']['id']}", json={"hidden": True}).status_code == 403
    who.current = principal(tenant=t, user=ids["boss"], scopes=WRITE)

    # 3. attendance, meeting mode, a decision and an action (one step to a ticket)
    a = cl.put(f"/review-meetings/{mid}/attendance", json={"people": [{"id": ids["boss"], "name": "Erin"}, {"id": ids["ana"], "name": "Ana"}]}).json()
    assert [p["name"] for p in a["attendees"]] == ["Erin", "Ana"]
    assert cl.post(f"/review-meetings/{mid}/start").json()["status"] == "live"
    d = cl.post(f"/review-meetings/{mid}/actions", json={"kind": "decision", "text": "Keep the old guard until March", "item_id": by["projects"]["id"]})
    assert d.status_code == 200 and d.json()["ticket_id"] is None
    no_owner = cl.post(f"/review-meetings/{mid}/actions", json={"kind": "action", "text": "Replace the infeed sensor"})
    assert no_owner.status_code == 422 and no_owner.json()["error"]["code"] == "REVIEW_ACTION_OWNER_REQUIRED"
    past = cl.post(f"/review-meetings/{mid}/actions", json={"kind": "action", "text": "x", "owner": {"id": ids["ana"], "name": "Ana"}, "due_on": "2026-12-01"})
    assert past.status_code == 422 and past.json()["error"]["code"] == "REVIEW_ACTION_DUE_IN_PAST"
    act = cl.post(f"/review-meetings/{mid}/actions", json={"kind": "action", "text": "Replace the infeed sensor", "item_id": by["losses"]["id"],
                                                          "owner": {"id": ids["ana"], "name": "Ana"}, "due_on": "2026-12-18", "author_name": "Erin"})
    assert act.status_code == 200, act.text
    act = act.json()
    assert act["ticket_id"] and act["ticket_number"].startswith("#") and act["owner_name"] == "Ana"
    with store.tenant_session(engine, t, ids["boss"]) as s:
        tk = tickets.get(s, uuid.UUID(act["ticket_id"]))
        assert tk["title"] == "Replace the infeed sensor" and tk["owner_name"] == "Ana" and str(tk["due_on"]) == "2026-12-18"
        assert tk["kind"] == "follow_up" and str(tk["line_id"]) == ln
        assert "Top losses" in tk["description"]

    # 4. the summary is final only after the meeting closes, goes out once
    assert cl.post(f"/review-meetings/{mid}/summary/send").status_code == 409
    assert cl.post(f"/review-meetings/{mid}/close").json()["status"] == "closed"
    assert cl.post(f"/review-meetings/{mid}/items", json={"title": "Too late"}).status_code in (409, 422)
    sm = cl.get(f"/review-meetings/{mid}/summary").json()
    assert sm["final"] and sm["attendees"] == ["Erin", "Ana"] and sm["decisions"] == ["Keep the old guard until March"]
    assert sm["actions"][0]["owner_name"] == "Ana" and sm["actions"][0]["ticket_number"] == act["ticket_number"]
    assert any(i["title"] == "Top losses" and i["notes"] == "Jams on the infeed" and i["over_time"] for i in sm["items"])
    assert cl.post(f"/review-meetings/{mid}/summary/send").json()["sent"] is True
    assert cl.post(f"/review-meetings/{mid}/summary/send").json()["sent"] is False
    with engine.begin() as c:
        n = c.execute(text("select count(*) from notification_event where event_type = 'review_summary' and tenant_id = :t"), {"t": t}).scalar()
        assert n == 1

    # 5. next week opens with last week's action: it is late (due the 18th, today the 21st); close each with its reason
    clock["now"] = u(2026, 12, 21, 12, 0)
    nxt = cl.post("/review-meetings", json={"scope_kind": "line", "scope_ref": ln, "week": "2026-12-15", "author_name": "Erin"}).json()
    assert nxt["week_start"] == "2026-12-14" and nxt["items"][0]["kind"] == "last_actions"
    assert [c["state"] for c in nxt["carried"]] == ["late"] and nxt["carried"][0]["text"] == "Replace the infeed sensor"
    nid, aid = nxt["id"], act["id"]
    assert cl.post(f"/review-meetings/{nid}/carried/{aid}", json={"outcome": "dropped", "reason": " "}).status_code == 422
    kept = cl.post(f"/review-meetings/{nid}/carried/{aid}", json={"outcome": "late", "reason": "Part is on back order"})
    assert kept.status_code == 200 and kept.json()["outcome"] == "late"
    n2 = cl.get(f"/review-meetings/{nid}").json()
    assert [(c["state"], c["reason"]) for c in n2["carried"]] == [("late", "Part is on back order")]
    with store.tenant_session(engine, t, ids["boss"]) as s:                                   # Ana finishes the ticket
        ana = (uuid.UUID(ids["ana"]), "Ana")
        for st, kw in (("in_progress", {}), ("done", {"close_reason": "fixed"})):
            tickets.set_status(s, uuid.UUID(act["ticket_id"]), ana, st, **kw)
    done = cl.get(f"/review-meetings/{nid}").json()
    assert [c["state"] for c in done["carried"]] == ["late"]                                  # kept late until a person closes it
    closed = cl.post(f"/review-meetings/{nid}/carried/{aid}", json={"outcome": "done"})
    assert closed.json()["outcome"] == "done"
    assert cl.get(f"/review-meetings/{nid}").json()["carried"][0]["state"] == "done"
    sm2 = cl.get(f"/review-meetings/{nid}/summary").json()
    assert sm2["carried"][0]["state"] == "done"

    # 6. a department and a plant use the same engine; a department needs its plant
    dep = cl.post("/review-meetings", json={"scope_kind": "department", "scope_ref": "process_engineering", "plant_id": ids["plant"], "week": "2026-12-08"})
    assert dep.status_code == 200 and dep.json()["scope_kind"] == "department"
    assert cl.post("/review-meetings", json={"scope_kind": "department", "scope_ref": "process_engineering"}).status_code == 422
    pl = cl.post("/review-meetings", json={"scope_kind": "plant", "scope_ref": ids["plant"], "week": "2026-12-08"}).json()
    assert pl["scope_name"] == "Lakeside" and "losses" in [i["kind"] for i in pl["items"]]
    assert "tickets" in [i["kind"] for i in pl["items"]]

    # 7. another company sees nothing
    who.current = principal(tenant=ids["other"], user=ids["stranger"], scopes=WRITE)
    assert cl.get(f"/review-meetings/{mid}").status_code == 404
    assert cl.post("/review-meetings", json={"scope_kind": "line", "scope_ref": ln}).status_code == 404

    # row-level security on every new table: the other company's session sees none of it, and cannot write into ours
    with store.tenant_session(engine, ids["other"], ids["stranger"]) as s:
        for table in ("review_meeting", "review_agenda_item", "review_action"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar() == 0
        with pytest.raises(Exception):
            s.conn.execute(text("insert into review_meeting (id, tenant_id, plant_id, scope_kind, scope_ref, scope_name, week_start) "
                                "values (gen_random_uuid(), :t, :p, 'plant', 'x', 'x', '2026-12-07')"), {"t": t, "p": ids["plant"]})
