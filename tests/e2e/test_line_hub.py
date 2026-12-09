"""E2E (brief 121): an engineer drafts a troubleshooting guide in their workspace, publishes it to the line, the
backup approves it while the owner is away, maintenance reads it at 02:00 from the floor app (read-only scope, the
owner still away), the engineer leaves the company and the handover moves their drafts to the backup.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). The routes are the real
``api.routes.line_hub`` on a local app (the lead registers them in api.main); review routing is
``rules.review_routing``; released content lands in the brief 106 library as a revision. No LLM, no network.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
GUIDE = ("E21 capper jam\n1. Stop the capper at the end of the cycle.\n2. Clear the cap from the starwheel pocket.\n"
         "3. Reset E21 on the HMI and run 10 caps.")


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.workspace_item')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0053 existed
                files = [MIGRATIONS / "0053_line_hub.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def plant(engine):
    """One company: Olga owns the line (and the company), Ben is her backup, Erin engineers, Tom maintains."""
    people: dict[str, str] = {}
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Line Hub E2E {uuid.uuid4().hex[:6]}"}).scalar_one()
        for name, role in (("olga", "owner"), ("ben", "member"), ("erin", "member"), ("tom", "member")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
            people[name] = str(uid)
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, tid, people["olga"]) as s:
        p = plants.create(s, "Bottling plant")
        ln = lines.create(s, p.id, "Line 3 capper")
        m = machines.create(s, ln.id, "Capper SC-400")
    return str(tid), people, str(ln.id), str(m.id)


def test_draft_publish_away_approval_night_read_and_handover(engine, plant, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import line_hub as routes

    tid, who_is, line_id, machine_id = plant
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    day = {"today": date(2026, 12, 8)}
    c.app.dependency_overrides[routes.get_hub_today] = lambda: day["today"]

    def as_(name: str, scopes=WRITE):
        who.current = principal(tenant=tid, user=who_is[name], scopes=scopes)
        return c

    # stewards: Olga owns the line, Ben is the backup; Olga goes on vacation
    r = as_("olga").put(f"/lines/{line_id}/stewards", json={"stewards": [
        {"user_id": who_is["olga"], "role": "owner", "display_name": "Olga"},
        {"user_id": who_is["ben"], "role": "backup", "display_name": "Ben"}]})
    assert r.status_code == 200 and r.json()["warnings"] == []
    as_("olga").put(f"/lines/{line_id}/stewards/{who_is['olga']}/away",
                    json={"away_from": "2026-12-08", "away_until": "2026-12-19"})

    # Erin drafts the guide in her workspace (private) and keeps a second draft for later
    erin = as_("erin")
    guide = erin.post("/workspace/items", json={"kind": "troubleshooting", "title": "E21 capper jam",
                                                "body": GUIDE, "line_id": line_id, "machine_id": machine_id})
    assert guide.status_code == 201, guide.text
    guide = guide.json()
    later = erin.post("/workspace/items", json={"kind": "note", "title": "Starwheel retrofit ideas",
                                                "body": "Look at a quick-change starwheel", "line_id": line_id}).json()
    assert as_("tom", READ).get(f"/workspace/items/{guide['id']}").status_code == 404     # private

    # Erin publishes to the line: a change request with a diff and a reason, routed to Ben (covering)
    cr = as_("erin").post(f"/lines/{line_id}/change-requests", json={
        "item_ids": [guide["id"]], "title": "E21 troubleshooting guide",
        "reason": "Night shift lost 40 min on E21 last week", "your_name": "Erin"})
    assert cr.status_code == 201, cr.text
    cr = cr.json()
    assert cr["routing"]["covering_name"] == "Ben" and cr["routing"]["primary_name"] == "Ben"
    assert cr["items"][0]["is_new"] and cr["diff_summary"]["added"] == 4
    assert as_("olga").get("/workspace/reviews").json()["items"] == []                  # she's away
    queue = as_("ben").get("/workspace/reviews").json()["items"]
    assert [q["id"] for q in queue] == [cr["id"]] and queue[0]["can_approve"]

    # Ben approves while Olga is away: merged into line main as a released library revision
    done = as_("ben").post(f"/change-requests/{cr['id']}/reviews", json={"decision": "approve"})
    assert done.status_code == 200, done.text
    done = done.json()
    assert (done["status"], done["approver_name"], done["covering_for"]) == ("merged", "Ben", "Olga")
    from store import library, tenant_session
    with tenant_session(engine, tid, who_is["ben"]) as s:
        rev = library.get_revision(s, uuid.UUID(done["items"][0]["revision_id"]))
    assert rev.status == "released" and rev.change_note == "Night shift lost 40 min on E21 last week"

    # 02:00 the next night: Tom (maintenance, read-only) opens the line from the floor app; Olga is still away
    day["today"] = date(2026, 12, 9)
    tom = as_("tom", READ)
    page = tom.get(f"/lines/{line_id}/hub").json()
    assert page["covering_note"] == "Olga is away until 2026-12-19. Ben is covering reviews and questions."
    assert page["stewards"]["ask"]["display_name"] == "Ben"
    main = tom.get(f"/lines/{line_id}/main", params={"machine_id": machine_id, "kind": "troubleshooting"}).json()
    assert [(m["title"], m["label"], m["approver_name"]) for m in main["items"]] == [("E21 capper jam", "A", "Ben")]
    assert main["items"][0]["body"] == GUIDE
    src = tom.get(f"/lines/{line_id}/answer-sources", params={"q": "E21"}).json()["sources"]
    assert [(x["label"], x["title"]) for x in src] == [("line main", "E21 capper jam")]   # never Erin's drafts
    assert tom.get(f"/lines/{line_id}/activity").json()[0]["approver_name"] == "Ben"

    # Erin leaves: Olga (company owner) runs the handover; removing Erin is blocked until then
    from store import service_session
    with pytest.raises(Exception, match="LINE_HUB_HANDOVER_REQUIRED"):
        with service_session(engine) as s:
            s.conn.execute(text("delete from tenant_member where tenant_id = :t and user_id = :u"),
                           {"t": tid, "u": who_is["erin"]})
    owned = as_("olga").get(f"/line-hub/members/{who_is['erin']}/owned").json()
    assert owned["handover_required"]
    assert {o["title"] for o in owned["items"]} == {"E21 capper jam", "Starwheel retrofit ideas"}
    h = as_("olga").post(f"/line-hub/members/{who_is['erin']}/handover",
                         json={"to_user": who_is["ben"], "to_name": "Ben"})
    assert h.status_code == 201, h.text
    assert set(h.json()["items_moved"]["workspace_items"]) == {guide["id"], later["id"]}
    mine = as_("ben").get("/workspace/items", params={"mine_only": True}).json()["items"]
    assert {i["id"] for i in mine} == {guide["id"], later["id"]}
    with service_session(engine) as s:                                                    # nothing orphaned
        s.conn.execute(text("delete from tenant_member where tenant_id = :t and user_id = :u"),
                       {"t": tid, "u": who_is["erin"]})
    assert tom.get(f"/lines/{line_id}/main").json()["items"][0]["title"] == "E21 capper jam"  # main unchanged
