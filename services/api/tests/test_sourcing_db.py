"""Sourcing routes on a real Postgres (migrations through 0032, RLS): suppliers -> RFQ for a line -> sent ->
AI extraction (FakeLLM) -> confirm -> rules.sourcing comparison -> decision -> on order. Needs
STORE_TEST_DATABASE_URL; skips otherwise.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import date, timedelta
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
        if raw.execute("select to_regclass('public.rfq')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0032 existed
                files = [REPO / "db" / "migrations" / "0032_sourcing.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("SRC Tenant A", "SRC Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


class Scripted:
    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        body = {"quotes": [{"catalog_number": {"value": "1756-L61/B", "quote": "1756-L61/B"},
                            "condition": {"value": "refurbished", "quote": "refurbished"},
                            "unit_price": {"value": "1240.00", "quote": "$1,240.00 each"},
                            "lead_time_days": {"value": 10, "quote": "ships in 10 days"},
                            "warranty_months": {"value": 12, "quote": "12 months warranty"},
                            "valid_until": {"value": "2027-01-31", "quote": "valid until 2027-01-31"}}]}
        return LLMResponse(text=json.dumps(body), model="fake-model-1", usage=Usage(400, 100))


@pytest.fixture
def env(engine, tenants, monkeypatch):
    import store
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import sourcing as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(store, "sourcing", None, raising=False)    # the route falls back to the real module
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, f"SRC plant {uuid.uuid4().hex[:5]}")
        line = lines.create(s, p.id, "Pack line 4")
        m = machines.create(s, line.id, "Palletizing robot")
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_sourcing_llm] = lambda: Scripted()
    who.current = principal(tenant=tid, user=uid, scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    return c, who, {"plant": p.id, "line": line.id, "machine": m.id}


def test_full_flow_on_postgres(env, tenants):
    c, who, ids = env
    tag = uuid.uuid4().hex[:5]
    sup = c.post("/sourcing/suppliers", json={"name": f"Phoenix Rebuild {tag}", "kind": "refurbisher",
                                              "conditions": ["refurbished"], "email": "q@phoenix.example"}).json()
    dist = c.post("/sourcing/suppliers", json={"name": f"Northline {tag}", "kind": "authorized",
                                               "authorized_for": ["Rockwell Automation"]}).json()
    need_by = (date.today() + timedelta(days=30)).isoformat()
    r = c.post("/sourcing/rfqs", json={
        "line_id": str(ids["line"]), "machine_id": str(ids["machine"]), "source": "lifecycle",
        "lines": [{"catalog_number": "1756-L61/B", "quantity": 2, "need_by": need_by,
                   "manufacturer": "Rockwell Automation", "conditions_allowed": ["new", "refurbished"]}],
        "supplier_ids": [sup["id"], dist["id"]]})
    assert r.status_code == 201, r.text
    rfq = r.json()
    msgs = c.get(f"/sourcing/rfqs/{rfq['id']}/messages").json()["items"]
    assert {m["supplier_name"] for m in msgs} == {sup["name"], dist["name"]}
    assert c.post(f"/sourcing/rfqs/{rfq['id']}/sent", json={"supplier_id": sup["id"]}).json()["status"] == "sent"
    reply = ("We offer 1756-L61/B refurbished at $1,240.00 each, ships in 10 days, 12 months warranty, "
             "valid until 2027-01-31.")
    ex = c.post(f"/sourcing/rfqs/{rfq['id']}/quotes/extract", json={"supplier_id": sup["id"], "text": reply})
    assert ex.status_code == 201, ex.text
    q = ex.json()["quotes"][0]
    assert q["unit_price"] in ("1240.0000", "1240.00", "1240") and q["valid_until"] == "2027-01-31"
    assert q["cited"]["lead_time_days"]["quote"] == "ships in 10 days"
    conf = c.post(f"/sourcing/quotes/{q['id']}/confirm", json={
        "catalog_number": "1756-L61/B", "condition": "refurbished", "unit_price": "1240", "currency": "USD",
        "lead_time_days": 10, "warranty_months": 12, "traceable": True, "valid_until": "2027-01-31",
        "quantity_available": 2})
    assert conf.status_code == 200, conf.text
    got = c.get(f"/sourcing/rfqs/{rfq['id']}").json()
    cmp = got["lines"][0]["comparison"]
    assert cmp["cheapest_acceptable"] == q["id"] and got["status"] == "quoting"
    d = c.post(f"/sourcing/rfqs/{rfq['id']}/decisions", json={
        "rfq_line_id": got["lines"][0]["id"], "quote_id": q["id"], "reason": "Only quote with warranty in time"})
    assert d.status_code == 201, d.text
    assert d.json()["status"] == "decided" and d.json()["lines"][0]["decision"]["status"] == "on_order"
    oo = c.post("/sourcing/on-order", json={"catalog_numbers": ["1756-L61"], "line_id": str(ids["line"])}).json()
    assert oo["parts"][0]["quantity"] == 2
    line = c.get(f"/lines/{ids['line']}/sourcing").json()
    assert line["items"][0]["status"] == "decided" and len(line["on_order"]) == 1
    roll = c.get(f"/plants/{ids['plant']}/sourcing").json()
    assert roll["totals"]["decided"] == 1 and roll["totals"]["on_order"] == 1
    # another tenant sees none of it
    tid_b, uid_b = tenants[1]
    from v3_harness import principal
    who.current = principal(tenant=tid_b, user=uid_b, scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    assert c.get(f"/sourcing/rfqs/{rfq['id']}").status_code == 404
    assert c.post("/sourcing/on-order", json={"catalog_numbers": ["1756-L61"]}).json()["parts"] == []
