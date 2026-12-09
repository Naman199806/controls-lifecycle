"""References routes on a real Postgres (all migrations, RLS): ended pilot with confirmed results -> draft story ->
plant edits and approves anonymised -> on the public list -> withdrawn -> gone; another tenant sees none of it.
Needs STORE_TEST_DATABASE_URL; skips otherwise."""
from __future__ import annotations

import os
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
NEW = ["0047_plans.sql", "0051_references.sql"]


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
        if raw.execute("select to_regclass('public.reference_story')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated earlier
                have_plan = raw.execute("select to_regclass('public.plan')").fetchone()[0] is not None
                files = [REPO / "db" / "migrations" / f for f in NEW[1 if have_plan else 0:]]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Refs Tenant A", "Refs Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import plans, references

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(plans.router, references.router)
    c.app.dependency_overrides[plans.get_plans_today] = lambda: date(2026, 12, 8)
    c.app.dependency_overrides[references.get_story_llm] = lambda: None
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=frozenset({"plant:read", "plant:write"}))
    return c, who


def test_pilot_results_to_public_story_and_withdrawal_on_real_store(engine, client, tenants):
    from store import lines, plants, tenant_session
    from store import pilot as pilot_store
    from v3_harness import principal

    c, who = client
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        plant = plants.create(s, "Plant R")
        line = lines.create(s, plant.id, "Press line 2")
    r = c.post(f"/plants/{plant.id}/pilot", json={"line_id": str(line.id), "start_date": "2027-01-04",
                                                  "criteria": [{"key": "discontinued_no_spare", "target": 10},
                                                               {"key": "stop_hours_avoided", "target": 4}]})
    assert r.status_code == 201, r.text
    plan_id = r.json()["plan"]["id"]
    with tenant_session(engine, tid, uid) as s:
        p = pilot_store.create_pilot(s, line.id, start_date=date(2027, 1, 4), cost_per_hour=900,
                                     cost_source="Plant controller", goals=["Find parts with no spare"])
        res = pilot_store.add_result(s, p.id, kind="parts_found", value=12, unit="parts",
                                     summary="Found 12 discontinued parts with no spare")
        pilot_store.confirm_result(s, res.id)
    assert c.post(f"/plans/{plan_id}/reference-story").status_code == 409             # the pilot has not ended
    c.post(f"/plans/{plan_id}/criteria/discontinued_no_spare/evidence", json={"text": "Line health", "value": 12})
    c.post(f"/plans/{plan_id}/criteria/discontinued_no_spare/confirm", json={"met": True})
    c.post(f"/plans/{plan_id}/status", json={"status": "active"})                      # pilots start as proposed (brief 132)
    assert c.post(f"/plans/{plan_id}/status", json={"status": "ended"}).status_code == 200

    d = c.post(f"/plans/{plan_id}/reference-story")
    assert d.status_code == 201, d.text
    st = d.json()["story"]
    assert d.json()["ai_status"] == "skipped" and st["title"] == "What a 30-day pilot found on one line"
    assert {m["source"].split(":")[0] for m in st["metrics"]} == {"pilot_result", "pilot_criteria", "plan"}
    sid = st["id"]
    assert c.post(f"/reference-stories/{sid}/submit").json()["status"] == "plant_review"
    c.patch(f"/reference-stories/{sid}", json={"anonymised_label": "Tier 1 automotive supplier, Ohio",
                                               "found": "Racklore found 12 discontinued parts with no spare."})
    assert sid not in c.get("/public/references").text                              # in review: not public
    ok = c.post(f"/reference-stories/{sid}/approve", json={"approved_by_name": "Dana Plant"})
    assert ok.status_code == 200 and ok.json()["public"] is True
    pub = c.get("/public/references")
    mine = [x for x in pub.json()["stories"] if x["id"] == sid]
    assert mine and mine[0]["who"] == "Tier 1 automotive supplier, Ohio" and "Dana" not in pub.text

    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=frozenset({"plant:read", "plant:write"}))
    assert c.get(f"/reference-stories/{sid}").status_code == 404
    assert c.post(f"/reference-stories/{sid}/withdraw").status_code == 404
    assert c.get("/references").json()["stories"] == []

    who.current = principal(tenant=tid, user=uid, scopes=frozenset({"plant:read", "plant:write"}))
    assert c.post(f"/reference-stories/{sid}/withdraw").json()["status"] == "withdrawn"
    assert sid not in c.get("/public/references").text
