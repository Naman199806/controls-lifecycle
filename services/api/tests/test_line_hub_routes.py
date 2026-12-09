"""Line Hub routes (brief 121). The flow runs on a real Postgres (all migrations, RLS) and skips without
STORE_TEST_DATABASE_URL; validation and mapping are tested without a database. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from datetime import date
from pathlib import Path

import pytest
from rules import review_routing as rr
from sqlalchemy import text

from api.routes import line_hub as routes

REPO = Path(__file__).resolve().parents[3]
TODAY = date(2026, 12, 8)
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
GUIDE = "1. Check the starwheel for a jammed cap.\n2. Clear it.\n3. Reset E21 on the HMI."


# ---- without a database -----------------------------------------------------------------------------

def test_validation():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    assert c.post("/workspace/items", json={"kind": "poem", "title": "x", "body": "y"}).status_code == 422
    assert c.post("/workspace/items", json={"kind": "note", "title": "", "body": "y"}).status_code == 422
    lid = uuid.uuid4()
    assert c.post(f"/lines/{lid}/change-requests", json={"item_ids": [], "title": "t", "reason": "r",
                                                        "your_name": "E"}).status_code == 422
    assert c.post(f"/change-requests/{uuid.uuid4()}/reviews", json={"decision": "merge"}).status_code == 422
    assert c.put(f"/lines/{lid}/stewards", json={"stewards": [
        {"user_id": str(uuid.uuid4()), "role": "owner", "display_name": "A"},
        {"user_id": str(uuid.uuid4()), "role": "owner", "display_name": "B"}]}).status_code == 422
    assert c.get("/line-hub/search", params={"q": ""}).status_code == 422


def test_stewards_out_says_who_covers():
    from types import SimpleNamespace as N
    o, b = uuid.uuid4(), uuid.uuid4()
    st = [N(user_id=o, role="owner", display_name="Olga", safety_reviewer=False, away_from=date(2026, 12, 1),
            away_until=date(2026, 12, 31)),
          N(user_id=b, role="backup", display_name="Ben", safety_reviewer=False, away_from=None, away_until=None)]
    out = routes.stewards_out(uuid.uuid4(), st, TODAY)
    assert out.covering.display_name == "Ben" and out.ask.display_name == "Ben" and out.warnings == []
    assert [x.away_today for x in out.stewards] == [True, False]
    out = routes.stewards_out(uuid.uuid4(), st[:1], TODAY)
    assert out.covering is None and out.ask is None and out.warnings == [rr.NO_BACKUP]


# ---- on a real database ------------------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.workspace_item')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0053 existed
                files = [REPO / "db" / "migrations" / "0053_line_hub.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    """Tenant A: owner (admin), backup, engineer, tech. Tenant B: one owner."""
    out: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        ta = conn.execute(text("insert into tenant (name) values ('Hub Tenant A') returning id")).scalar_one()
        tb = conn.execute(text("insert into tenant (name) values ('Hub Tenant B') returning id")).scalar_one()
        for name, t, role in (("owner", ta, "owner"), ("backup", ta, "member"), ("eng", ta, "member"),
                              ("tech", ta, "member"), ("other", tb, "owner")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t, "u": uid, "r": role})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    day = {"today": TODAY}
    c.app.dependency_overrides[routes.get_hub_today] = lambda: day["today"]

    def as_(name: str, scopes=WRITE):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=scopes)
        return c
    return as_, day


def a_line(engine, tenant: str, user: str) -> tuple[str, str]:
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, tenant, user) as s:
        p = plants.create(s, f"Hub plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Capper line")
        m = machines.create(s, ln.id, "Capper 1")
    return str(ln.id), str(m.id)


def test_draft_publish_backup_approves_while_owner_away_and_everyone_reads_main(engine, client, people):
    as_, day = client
    uid = {k: v[1] for k, v in people.items()}
    line_id, machine_id = a_line(engine, *people["owner"])
    c = as_("owner")
    r = c.put(f"/lines/{line_id}/stewards", json={"stewards": [
        {"user_id": uid["owner"], "role": "owner", "display_name": "Olga Owner"}]})
    assert r.status_code == 200, r.text
    assert r.json()["warnings"] == [rr.NO_BACKUP]                         # saved, with a warning until a backup
    r = c.put(f"/lines/{line_id}/stewards", json={"stewards": [
        {"user_id": uid["owner"], "role": "owner", "display_name": "Olga Owner"},
        {"user_id": uid["backup"], "role": "backup", "display_name": "Ben Backup"}]})
    assert r.json()["warnings"] == [] and r.json()["ask"]["display_name"] == "Olga Owner"
    assert as_("tech").put(f"/lines/{line_id}/stewards", json={"stewards": []}).status_code == 403

    # the engineer drafts a guide in their workspace; nobody else sees it
    c = as_("eng")
    w = c.post("/workspace/items", json={"kind": "troubleshooting", "title": "Capper jam E21", "body": GUIDE,
                                         "line_id": line_id, "machine_id": machine_id}).json()
    assert w["mine"] and w["status"] == "draft" and w["label"] == "draft"
    assert as_("backup").get(f"/workspace/items/{w['id']}").status_code == 404
    assert as_("owner").get("/workspace/items").json()["items"] == []

    # the owner goes away; the request is routed to the backup
    assert as_("owner").put(f"/lines/{line_id}/stewards/{uid['owner']}/away",
                            json={"away_from": "2026-12-07", "away_until": "2026-12-20"}).status_code == 200
    assert as_("tech").put(f"/lines/{line_id}/stewards/{uid['owner']}/away", json={}).status_code == 403
    c = as_("eng")
    cr = c.post(f"/lines/{line_id}/change-requests", json={"item_ids": [w["id"]], "title": "E21 guide",
                                                           "reason": "Techs keep asking", "your_name": "Erin"}).json()
    assert cr["status"] == "open" and not cr["safety"] and cr["mine"] and not cr["can_approve"]
    assert cr["routing"]["primary_name"] == "Ben Backup" and cr["routing"]["covering_name"] == "Ben Backup"
    assert cr["diff_summary"] == {"items": 1, "new": 1, "added": 3, "removed": 0}
    assert c.post(f"/change-requests/{cr['id']}/reviews", json={"decision": "approve"}).status_code == 403

    hub = as_("tech").get(f"/lines/{line_id}/hub").json()
    assert hub["covering_note"] == "Olga Owner is away until 2026-12-20. Ben Backup is covering reviews and questions."
    assert hub["open_change_requests"] == 1 and hub["waiting_on_me"] == 0
    assert as_("owner").get("/workspace/reviews").json()["items"] == []          # away: not routed to the owner
    assert [x["id"] for x in as_("backup").get("/workspace/reviews").json()["items"]] == [cr["id"]]
    assert as_("tech").post(f"/change-requests/{cr['id']}/reviews", json={"decision": "approve",
                                                                         "your_name": "Tom"}).status_code == 403

    r = as_("backup").post(f"/change-requests/{cr['id']}/reviews", json={"decision": "approve",
                                                                        "comment": "Matches nights"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["status"] == "merged" and got["approver_name"] == "Ben Backup" and got["covering_for"] == "Olga Owner"
    assert got["items"][0]["revision_id"]

    # maintenance reads line main
    main = as_("tech", READ).get(f"/lines/{line_id}/main").json()["items"]
    assert [(m["title"], m["body"], m["label"], m["approver_name"]) for m in main] == [
        ("Capper jam E21", GUIDE, "A", "Ben Backup")]
    one = as_("tech", READ).get(f"/line-main/{main[0]['id']}").json()
    assert one["history"][0]["change_note"] == "Techs keep asking"
    act = as_("tech", READ).get(f"/lines/{line_id}/activity").json()
    assert [(a["title"], a["approver_name"]) for a in act] == [("E21 guide", "Ben Backup")]
    assert as_("eng").get(f"/workspace/items/{w['id']}").json()["status"] == "published"

    # the floor suggests an edit; the owner is back and reviews it
    day["today"] = date(2026, 12, 22)
    sug = as_("tech", READ).post(f"/line-main/{main[0]['id']}/suggest",
                                 json={"body": GUIDE + "\n4. Check the jam photo-eye.", "reason": "Twice on nights",
                                       "your_name": "Tom Tech"})
    assert sug.status_code == 201, sug.text
    s = sug.json()
    assert s["source"] == "floor_suggestion" and s["routing"]["primary_name"] == "Olga Owner"
    assert [d for d in s["items"][0]["diff"] if d["op"] == "+"] == [{"op": "+", "text": "4. Check the jam photo-eye."}]
    r = as_("owner").post(f"/change-requests/{s['id']}/reviews", json={"decision": "request_changes"})
    assert r.status_code == 422                                                # say what to change
    r = as_("owner").post(f"/change-requests/{s['id']}/reviews", json={"decision": "request_changes",
                                                                      "comment": "Name the sensor tag"})
    assert r.json()["status"] == "changes_requested"
    assert as_("tech", READ).post(f"/change-requests/{s['id']}/close", json={"reason": "Will redo"}).json()[
        "status"] == "closed"

    # search and answer sources
    sr = as_("eng").get("/line-hub/search", params={"q": "starwheel", "line_id": line_id}).json()
    assert [m["title"] for m in sr["main"]] == ["Capper jam E21"] and sr["workspace"][0]["id"] == w["id"]
    srcs = as_("tech", READ).get(f"/lines/{line_id}/answer-sources", params={"q": "starwheel"}).json()
    assert [x["label"] for x in srcs["sources"]] == ["line main"]


def test_safety_content_needs_the_owner_even_when_the_backup_covers(engine, client, people):
    as_, day = client
    day["today"] = TODAY
    uid = {k: v[1] for k, v in people.items()}
    line_id, _ = a_line(engine, *people["owner"])
    as_("owner").put(f"/lines/{line_id}/stewards", json={"stewards": [
        {"user_id": uid["owner"], "role": "owner", "display_name": "Olga Owner", "away_from": "2026-12-07",
         "away_until": "2026-12-20"},
        {"user_id": uid["backup"], "role": "backup", "display_name": "Ben Backup"}]})
    c = as_("eng")
    w = c.post("/workspace/items", json={"kind": "sop", "title": "Starwheel change", "line_id": line_id,
                                         "body": "Apply LOTO on the main disconnect, open the guard door."}).json()
    cr = c.post(f"/lines/{line_id}/change-requests", json={"item_ids": [w["id"]], "title": "Starwheel SOP",
                                                           "reason": "New starwheel", "your_name": "Erin"}).json()
    assert cr["safety"] and "loto" in cr["safety_matched"] and cr["routing"]["state"] == "unrouted"
    assert cr["routing"]["rule"] == "REVIEW-SAFETY-1"
    r = as_("backup").post(f"/change-requests/{cr['id']}/reviews", json={"decision": "approve"})
    assert r.status_code == 403 and "safety" in r.json()["detail"]
    day["today"] = date(2026, 12, 21)                                       # the owner is back
    r = as_("owner").post(f"/change-requests/{cr['id']}/reviews", json={"decision": "approve"})
    assert r.status_code == 200 and r.json()["status"] == "merged" and r.json()["covering_for"] is None


def test_handover_routes_and_another_tenant(engine, client, people):
    as_, day = client
    day["today"] = TODAY
    uid = {k: v[1] for k, v in people.items()}
    line_id, _ = a_line(engine, *people["owner"])
    w = as_("tech").post("/workspace/items", json={"kind": "pm_note", "title": "Cam follower wear",
                                                   "body": "Check every 500 h", "line_id": line_id}).json()
    assert as_("eng").get(f"/line-hub/members/{uid['tech']}/owned").status_code == 403
    owned = as_("owner").get(f"/line-hub/members/{uid['tech']}/owned").json()
    assert owned["handover_required"] and [o["title"] for o in owned["items"]] == ["Cam follower wear"]
    h = as_("owner").post(f"/line-hub/members/{uid['tech']}/handover",
                          json={"to_user": uid["backup"], "to_name": "Ben Backup"})
    assert h.status_code == 201, h.text
    assert h.json()["items_moved"]["workspace_items"] == [w["id"]]
    assert as_("owner").get(f"/line-hub/members/{uid['tech']}/owned").json()["handover_required"] is False
    assert as_("backup").get(f"/workspace/items/{w['id']}").json()["mine"]
    assert any(x["id"] == h.json()["id"] for x in as_("owner").get("/line-hub/handovers").json())
    # tenant B sees none of it
    o = as_("other")
    assert o.get(f"/lines/{line_id}/main").status_code == 404
    assert o.get(f"/workspace/items/{w['id']}").status_code == 404
    assert o.get(f"/lines/{line_id}/stewards").status_code == 404


def test_personal_notes_and_suggestions_move_in(engine, client, people):
    as_, day = client
    line_id, machine_id = a_line(engine, *people["owner"])
    from store import library, tenant_session
    with tenant_session(engine, *people["owner"]) as s:
        library.add_suggestions(s, [library.SuggestionIn(machine_id=uuid.UUID(machine_id), section="tips",
                                                         text="Warm the glue 10 min", cites=[], source_key="x:1")])
    r = as_("owner").post(f"/lines/{line_id}/hub/adopt-suggestions").json()
    assert (r["created"], r["skipped"]) == (1, 0)
    n = as_("eng").post("/workspace/notes/import", json={"notes": [{"key": "k1", "title": "Tip", "body": "B",
                                                                   "line_id": line_id}]}).json()
    assert n["created"] == 1
    assert as_("eng").post("/workspace/notes/import", json={"notes": [{"key": "k1", "title": "Tip", "body": "B"}]}
                           ).json()["skipped"] == 1
