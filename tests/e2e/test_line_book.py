"""E2E (brief 202): the line book across routes, store, teams (200) and Management of change (125), on a real Postgres.

1. A General note is edited and published at once; the history shows who and when, and anyone reverts it.
2. A setpoint change on the filler is proposed with a diff, three teams (Controls, Production, Quality) approve, it is
   published as version 1, a Management of change entry is approved, and the operators acknowledge "read and understood";
   the line page counts who has not.
3. A rejected change publishes nothing. A change with a later effective date waits for it.
4. Another company sees none of it, and a General section cannot hide a Controlled edit behind a direct save.

Real routes (``api.routes.line_book``) on a local app; no LLM, no network, synthetic data. Skips without a database.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
WRITE = frozenset({"plant:read", "plant:write"})
SETPOINTS = {"columns": [{"key": "name", "label": "Setpoint", "unit": ""}, {"key": "value", "label": "Value", "unit": "ml"},
                         {"key": "min", "label": "Min", "unit": "ml"}, {"key": "max", "label": "Max", "unit": "ml"}],
             "rows": [{"id": "fill", "cells": {"name": "Fill volume", "value": "500", "min": "490", "max": "510"}}]}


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
        if raw.execute("select to_regclass('public.book_page')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:
                files = [MIGRATIONS / "0202_line_book.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def plant(engine):
    """Company A: an admin, Controls / Production / Quality leads, an operator and a requester; a line with a filler.
    Company B: one owner."""
    from store import lines, machines, plants, routing, tenant_session

    out: dict = {}
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Book E2E a {uuid.uuid4().hex[:6]}"}).scalar_one()
        btid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Book E2E b {uuid.uuid4().hex[:6]}"}).scalar_one()
        for key, name, role, tenant in (("admin", "Erin Admin", "owner", tid), ("ctl", "Dev Controls", "member", tid),
                                        ("prod", "Pat Production", "member", tid), ("qual", "Quinn Quality", "member", tid),
                                        ("op", "Olive Operator", "member", tid), ("req", "Rae Requester", "member", tid),
                                        ("b", "Bea Other", "owner", btid)):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tenant, "u": uid, "r": role})
            out[key] = (str(tenant), str(uid), name)
    a = out["admin"]
    with tenant_session(engine, a[0], a[1]) as s:
        p = plants.create(s, "Bottling plant")
        ln = lines.create(s, p.id, "Line 2")
        m = machines.create(s, ln.id, "Filler 2")
        teams = {t["name"]: t["id"] for t in routing.config(s, p.id)["teams"]}
        for key, team in (("ctl", "Controls"), ("prod", "Production"), ("qual", "Quality")):
            routing.save_team(s, p.id, name=team, team_id=teams[team], lead=(uuid.UUID(out[key][1]), out[key][2]),
                              members=[(uuid.UUID(out["op"][1]), out["op"][2])] if key == "prod" else [])
    out.update(plant=str(p.id), line=str(ln.id), machine=str(m.id), teams={k: str(v) for k, v in teams.items()})
    return out


@pytest.fixture
def client(engine, monkeypatch):
    from v3_harness import make_client

    from api.routes import line_book as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    return make_client(routes.router)


def _as(who, plant, key):
    from v3_harness import principal
    t, u, _ = plant[key]
    who.current = principal(tenant=t, user=u, scopes=WRITE)
    return plant[key][2]


def _section(c, plant, kind):
    page = c.get(f"/lines/{plant['line']}/book", params={"your_name": "Erin Admin"}).json()
    return page, next(x for x in page["sections"] if x["type"] == kind)


def _approve_all(c, who, plant, cid, teams=("ctl", "prod", "qual")):
    out = None
    for key, team in [x for x in (("ctl", "Controls"), ("prod", "Production"), ("qual", "Quality")) if x[0] in teams]:
        name = _as(who, plant, key)
        out = c.post(f"/book/changes/{cid}/decisions", json={"team_id": plant["teams"][team], "decision": "approve",
                                                             "comment": "OK", "your_name": name})
        assert out.status_code == 200, out.text
    return out.json()


def test_general_note_publishes_at_once_and_anyone_reverts(plant, client):
    c, who = client
    _as(who, plant, "admin")
    page, sec = _section(c, plant, "how_to")
    assert sec["controlled"] is False and page["kind"] == "line" and page["path"][-1]["name"] == "Line 2"
    name = _as(who, plant, "op")
    put = c.put(f"/book/sections/{sec['id']}", json={"content": {"text": "Wipe the capper sensor weekly"}, "your_name": name, "summary": "First tip"})
    assert put.status_code == 200 and put.json()["version"] == 1                        # no approval, live at once
    assert c.get(f"/book/pages/{page['id']}").json()["sections"][2]["version"] in (0, 1)
    name = _as(who, plant, "req")
    assert c.put(f"/book/sections/{sec['id']}", json={"content": {"text": "Wipe it every shift"}, "your_name": name}).json()["version"] == 2
    hist = c.get(f"/book/sections/{sec['id']}/versions").json()
    assert [(h["version"], h["by_name"]) for h in hist] == [(2, "Rae Requester"), (1, "Olive Operator")]
    d = c.get(f"/book/sections/{sec['id']}/versions/2/diff").json()
    assert d["changed"] and any(x["op"] == "add" for x in d["lines"])
    back = c.post(f"/book/sections/{sec['id']}/revert", json={"version": 1, "your_name": name}).json()
    assert back["version"] == 3 and back["content"]["text"] == "Wipe the capper sensor weekly"


def test_setpoint_change_three_teams_approve_published_operators_acknowledge(plant, client):
    c, who = client
    _as(who, plant, "admin")
    page, sec = _section(c, plant, "settings")
    assert sec["controlled"] is True and sec["team_names"]
    name = _as(who, plant, "req")
    direct = c.put(f"/book/sections/{sec['id']}", json={"content": SETPOINTS, "your_name": name})
    assert direct.status_code == 409 and direct.json()["error"]["code"] == "STORE_INVALID_TRANSITION"      # no back door
    made = c.post(f"/book/sections/{sec['id']}/changes", json={
        "content": SETPOINTS, "reason": "Product spec moved to 500 ml", "your_name": name, "submit": True,
        "impact": {"lines": ["Line 2"], "machines": ["Filler 2"], "shifts": ["day", "night"]}})
    assert made.status_code == 201, made.text
    ch = made.json()
    assert ch["status"] == "in_review" and ch["moc_ref"] and [t["name"] for t in ch["teams"]] == ["Controls", "Production", "Quality"]
    assert ch["diff"]["rows"][0]["status"] == "added" and ch["diff"]["summary"] == "1 row added"
    assert c.get(f"/book/pages/{page['id']}").json()["sections"][next(i for i, x in enumerate(page["sections"]) if x["id"] == sec["id"])]["version"] == 0
    # comments thread
    assert c.post(f"/book/changes/{ch['id']}/comments", json={"text": "Photo of the sight glass attached", "your_name": name}).status_code == 201
    # a non-member cannot decide for Controls
    other = _as(who, plant, "qual")
    bad = c.post(f"/book/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Controls"], "decision": "approve", "your_name": other})
    assert bad.status_code == 403
    # waiting for me
    _as(who, plant, "ctl")
    waiting = c.get(f"/plants/{plant['plant']}/book/changes", params={"waiting_for_me": "true"}).json()["items"]
    assert [w["id"] for w in waiting] == [ch["id"]]
    done = _approve_all(c, who, plant, ch["id"])
    assert done["status"] == "published" and done["published_version"] == 1 and done["moc_status"] == "approved"
    assert [t["state"] for t in done["teams"]] == ["approved"] * 3
    # published: the page shows the approved setpoints; the operator must acknowledge
    _as(who, plant, "op")
    got = c.get(f"/book/pages/{page['id']}").json()
    live = next(x for x in got["sections"] if x["id"] == sec["id"])
    assert live["version"] == 1 and live["content"]["rows"][0]["cells"]["value"] == "500" and got["unacknowledged"] >= 1
    mine = c.get("/book/acks/mine").json()
    assert len(mine) == 1 and mine[0]["required"] and mine[0]["headline"].startswith("Changed: Line 2")
    un = c.get(f"/lines/{plant['line']}/book/unacknowledged").json()
    assert un["count"] >= 1 and "Olive Operator" in un["people"]
    assert c.post(f"/book/acks/{mine[0]['id']}/ack").json()["acked_at"]
    assert c.get("/book/acks/mine").json() == []
    assert "Olive Operator" not in c.get(f"/lines/{plant['line']}/book/unacknowledged").json()["people"]
    # the key facts card and the old version
    kf = c.get(f"/book/pages/{page['id']}/key-facts").json()
    assert {f["key"]: f["value"] for f in kf["facts"]}["settings"].startswith("Fill volume")
    assert c.get(f"/book/sections/{sec['id']}/versions/1").json()["content"]["rows"][0]["cells"]["value"] == "500"
    # search finds the approved text
    hits = c.get(f"/plants/{plant['plant']}/book/search", params={"q": "fill volume"}).json()
    assert hits and hits[0]["section_title"] and hits[0]["page_id"] == page["id"]


def test_reject_publishes_nothing_and_effective_date_waits(plant, client):
    c, who = client
    _as(who, plant, "admin")
    page, sec = _section(c, plant, "recipe")
    name = _as(who, plant, "req")
    ch = c.post(f"/book/sections/{sec['id']}/changes", json={"content": SETPOINTS, "reason": "New recipe", "your_name": name, "submit": True}).json()
    qname = _as(who, plant, "qual")
    needs = c.post(f"/book/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Quality"], "decision": "reject", "your_name": qname})
    assert needs.status_code == 422                                              # a reason is required
    rej = c.post(f"/book/changes/{ch['id']}/decisions", json={"team_id": plant["teams"]["Quality"], "decision": "reject",
                                                              "comment": "Limits not validated", "your_name": qname}).json()
    assert rej["status"] == "rejected" and rej["closed_reason"] == "Limits not validated" and rej["moc_status"] == "rejected"
    _as(who, plant, "op")
    assert next(x for x in c.get(f"/book/pages/{page['id']}").json()["sections"] if x["id"] == sec["id"])["version"] == 0
    # a later effective date waits for it
    name = _as(who, plant, "req")
    later = c.post(f"/book/sections/{sec['id']}/changes", json={"content": SETPOINTS, "reason": "Next quarter", "your_name": name,
                                                                 "submit": True, "effective_on": "2999-01-01"}).json()
    done = _approve_all(c, who, plant, later["id"], teams=("prod", "qual"))       # recipes: Production + Quality
    assert done["status"] == "approved" and done["published_at"] is None


def test_make_general_is_a_change_and_settings_are_admin_only(plant, client):
    c, who = client
    name = _as(who, plant, "admin")
    r = c.put(f"/plants/{plant['plant']}/book/settings/settings", json={"controlled": False})
    assert r.status_code == 409
    mg = c.post(f"/plants/{plant['plant']}/book/settings/settings/make-general", json={"reason": "Settings move to MES", "your_name": name})
    assert mg.status_code == 201 and mg.json()["kind"] == "make_general" and len(mg.json()["teams"]) == 3
    _as(who, plant, "req")
    assert c.put(f"/plants/{plant['plant']}/book/settings/faq", json={"controlled": True}).status_code == 403
    _approve_all(c, who, plant, mg.json()["id"])
    _as(who, plant, "op")
    types = {t["key"]: t for t in c.get(f"/plants/{plant['plant']}/book/settings").json()["types"]}
    assert types["settings"]["controlled"] is False and types["safety"]["controlled"] is True


def test_history_export_and_isolation(plant, client):
    c, who = client
    _as(who, plant, "admin")
    page, sec = _section(c, plant, "settings")
    name = _as(who, plant, "req")
    ch = c.post(f"/book/sections/{sec['id']}/changes", json={"content": SETPOINTS, "reason": "=cmd|' /C calc'!A0", "your_name": name, "submit": True}).json()
    _approve_all(c, who, plant, ch["id"])
    _as(who, plant, "admin")
    csv_ = c.get(f"/plants/{plant['plant']}/book/audit", params={"format": "csv"})
    body = csv_.content.decode("utf-8-sig")
    assert csv_.status_code == 200 and "Published (approved change)" in body and "Dev Controls" in body and "'=cmd" in body   # formula guarded
    js = c.get(f"/plants/{plant['plant']}/book/audit", params={"format": "json", "page_id": page["id"]}).json()
    assert js["count"] >= 4 and js["head"][0] == "When (UTC)"
    pdf = c.get(f"/plants/{plant['plant']}/book/audit", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    # another company
    _as(who, plant, "b")
    assert c.get(f"/book/pages/{page['id']}").status_code == 404
    assert c.get(f"/book/changes/{ch['id']}").status_code == 404
    assert c.get(f"/plants/{plant['plant']}/book/search", params={"q": "Fill volume"}).status_code == 404


def test_archive_a_free_page_and_undo_puts_it_back(plant, client):
    """Brief 254: archiving acts at once and the 10-second Undo calls the same route with archived=false.
    Nothing is deleted: the page leaves the lists while archived, keeps its sections, and is listed again when restored."""
    c, who = client
    name = _as(who, plant, "admin")
    made = c.post(f"/plants/{plant['plant']}/book/pages", json={"title": "Shift handover notes", "your_name": name, "sections": ["notes"]})
    assert made.status_code == 201, made.text
    page = made.json()

    def listed() -> bool:
        return any(p["id"] == page["id"] for p in c.get(f"/plants/{plant['plant']}/book").json()["pages"])

    assert listed() and page["archived"] is False
    gone = c.post(f"/book/pages/{page['id']}/archive", json={"archived": True})
    assert gone.status_code == 200 and gone.json()["archived"] is True
    assert not listed()                                                                  # hidden from the lists
    kept = c.get(f"/book/pages/{page['id']}").json()
    assert kept["archived"] is True and len(kept["sections"]) == len(page["sections"])   # nothing deleted
    back = c.post(f"/book/pages/{page['id']}/archive", json={"archived": False})         # what Undo calls
    assert back.status_code == 200 and back.json()["archived"] is False
    assert listed()
    # a member without write access cannot archive
    from v3_harness import principal
    t, u, _ = plant["op"]
    who.current = principal(tenant=t, user=u, scopes=frozenset({"plant:read"}))
    assert c.post(f"/book/pages/{page['id']}/archive", json={"archived": True}).status_code == 403
