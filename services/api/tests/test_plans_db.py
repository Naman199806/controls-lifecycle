"""Plans routes on a real Postgres (all migrations, RLS): pilot -> evidence -> confirm -> results PDF -> quote PDF ->
signed order form, and another tenant sees none of it. Needs STORE_TEST_DATABASE_URL; skips otherwise."""
from __future__ import annotations

import hashlib
import os
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]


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
        if raw.execute("select to_regclass('public.plan')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0047 existed
                files = [REPO / "db" / "migrations" / "0047_plans.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Plans Tenant A", "Plans Tenant B"):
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

    from api.routes import plans

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(plans.router)
    c.app.dependency_overrides[plans.get_plans_today] = lambda: date(2026, 12, 8)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=frozenset({"plant:read", "plant:write"}))
    return c, who


def test_pilot_to_signed_order_form_on_real_store_with_rls(engine, client, tenants):
    from store import lines, plants, tenant_session

    c, who = client
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        plant = plants.create(s, "Plant P")
        line = lines.create(s, plant.id, "Filler line 1")
        lines.create(s, plant.id, "Line 2")
    r = c.post(f"/plants/{plant.id}/pilot", json={
        "line_id": str(line.id), "start_date": "2027-01-04", "fiscal_year_start_month": 7,
        "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "cited_rungs_check_out"}]})
    assert r.status_code == 201, r.text
    pid = r.json()["plan"]["id"]
    ev = c.post(f"/plans/{pid}/criteria/discontinued_no_spare/evidence", json={"text": "14 with no spare", "value": 14})
    assert ev.status_code == 200 and ev.json()["suggested_met"] is True
    assert c.post(f"/plans/{pid}/criteria/discontinued_no_spare/confirm", json={"met": True}).json()["met"] is True
    assert c.post(f"/plans/{pid}/criteria/cited_rungs_check_out/confirm", json={"met": True}).status_code == 200
    d = c.get(f"/plans/{pid}").json()
    assert d["summary"]["headline"] == "All 2 success criteria met and confirmed."
    res = c.get(f"/plans/{pid}/results.pdf")
    assert res.status_code == 200 and res.content == c.get(f"/plans/{pid}/results.pdf").content

    q = c.post(f"/plans/{pid}/quotes", json={}).json()
    assert (q["kind"], q["lines"], q["amount"], q["start_date"], q["end_date"]) == (
        "line", 2, 9000, "2027-07-01", "2028-06-30")                 # July budget year
    pdf = c.get(f"/quotes/{q['id']}/pdf").content
    assert q["pdf_ref"] == "sha256:" + hashlib.sha256(pdf).hexdigest()
    signed = c.post(f"/quotes/{q['id']}/sign", json={"signed_by_name": "Pat", "signed_on": "2026-12-20"})
    assert signed.status_code == 200 and signed.json()["status"] == "signed"
    assert c.put(f"/plants/{plant.id}/referral", json={"integrator": "Northwind Controls"}).status_code == 200
    assert c.get(f"/plants/{plant.id}/plan").json()["referral"]["integrator"] == "Northwind Controls"

    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=who.current.scopes)
    assert c.get(f"/plans/{pid}").status_code == 404
    assert c.get(f"/quotes/{q['id']}/pdf").status_code == 404
    assert c.get(f"/plants/{plant.id}/plan").status_code == 404
    assert c.put(f"/plants/{plant.id}/referral", json={"integrator": "Mallory"}).status_code == 404
    assert c.post(f"/plants/{plant.id}/pilot", json={
        "line_id": str(line.id), "criteria": [{"key": "discontinued_no_spare"}, {"key": "mttr_repeat_faults"}]}
    ).status_code == 404
