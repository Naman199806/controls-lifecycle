"""AI usage routes (brief 130). Runs on a real Postgres (all migrations, RLS); skips without STORE_TEST_DATABASE_URL.
Validation and the store adapters are also tested without one. No network, no LLM (FakeLLM).

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import ai_usage as routes

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read"})


def test_validation_without_a_database():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": -1}).status_code == 422
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 10, "alert_at_pct": 0}).status_code == 422
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 10, "alert_at_pct": 101}).status_code == 422
    assert c.put("/ai-usage/budget", json={}).status_code == 422
    assert c.get("/ai-usage", params={"month": "2026-13"}).status_code == 422
    assert c.get("/ai-usage", params={"month": "soon"}).status_code == 422


def test_budget_out_states():
    from store.ai_usage import BudgetSnapshot
    snap = lambda spent, cap: BudgetSnapshot(spent_usd=spent, cap_usd=cap, alert_at_pct=80, month_start=NOW)
    assert routes.budget_out(snap(10, None)).state == "unlimited"
    assert routes.budget_out(snap(10, 100)).state == "ok"
    warn = routes.budget_out(snap(85, 100))
    assert (warn.state, warn.pct) == ("warn", 85.0) and "80%" in warn.message
    spent = routes.budget_out(snap(100, 100))
    assert spent.state == "exhausted" and "search results" in spent.message and "no ai-written" in spent.message.lower()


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
        if raw.execute("select to_regclass('public.ai_usage')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0059 existed
                files = [REPO / "db" / "migrations" / "0059_ai_usage.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name, role in (("AI Usage Admin", "owner"), ("AI Usage Other", "owner"), ("AI Usage Member", "member")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_ai_usage_now] = lambda: NOW
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=SCOPES)
    return c, who, principal


def seed(engine, tenant, rows):
    from store import ai_usage as au
    from store import lines, plants, tenant_session
    with tenant_session(engine, *tenant) as s:
        ln = lines.create(s, plants.create(s, f"AI plant {uuid.uuid4().hex[:6]}").id, "Capper line")
        for feature, cost, ms, hit in rows:
            au.record(s, au.UsageIn(tenant_id=s.tenant_id, feature=feature, model="claude-haiku-5-5",
                                    input_tokens=0 if hit else 900, output_tokens=0 if hit else 100,
                                    cost_usd=Decimal(cost), cache_hit=hit, budget_fallback=False, latency_ms=ms,
                                    at=NOW, line_id=ln.id))
    return str(ln.id)


def test_summary_budget_flow_and_admin_only(engine, client, tenants):
    c, who, principal = client
    line_id = seed(engine, tenants[0], [("troubleshoot", "0.40", 900, False), ("troubleshoot", "0", 3, True),
                                        ("nameplate", "0.10", 200, False)])
    r = c.get("/ai-usage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["month"] == "2026-12" and body["calls"] == 3 and body["cache_hits"] == 1
    assert body["cost_usd"] == pytest.approx(0.5) and body["cache_hit_rate"] == pytest.approx(1 / 3)
    assert body["budget"]["state"] == "unlimited" and body["budget"]["monthly_cap_usd"] is None
    f = {x["feature"]: x for x in body["by_feature"]}
    assert f["troubleshoot"]["cost_usd"] == pytest.approx(0.4) and f["troubleshoot"]["p50_ms"] == 900
    assert [x["line_id"] for x in body["by_line"]] == [line_id] and body["by_line"][0]["name"] == "Capper line"
    assert "estimate" in body["note"].lower()

    r = c.put("/ai-usage/budget", json={"monthly_cap_usd": 0.6, "alert_at_pct": 80})
    assert r.status_code == 200, r.text
    assert (r.json()["state"], r.json()["spent_usd"], r.json()["monthly_cap_usd"]) == ("warn", pytest.approx(0.5), 0.6)
    assert c.get("/ai-usage/budget").json()["pct"] == pytest.approx(83.3, abs=0.1)
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 0.5}).json()["state"] == "exhausted"
    assert c.get("/ai-usage", params={"month": "2026-11"}).json()["calls"] == 0
    d = c.delete("/ai-usage/budget")
    assert d.status_code == 200 and d.json()["state"] == "unlimited"

    who.current = principal(tenant=tenants[2][0], user=tenants[2][1], scopes=SCOPES)      # a plain member
    assert c.get("/ai-usage").status_code == 403
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 5}).status_code == 403
    assert c.delete("/ai-usage/budget").status_code == 403
    assert c.get("/ai-usage/budget").status_code == 200                                   # the warning banner is for everyone


def test_another_company_sees_none_of_it(engine, client, tenants):
    c, who, principal = client
    seed(engine, tenants[0], [("troubleshoot", "1", 100, False)])
    c.put("/ai-usage/budget", json={"monthly_cap_usd": 1})
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=SCOPES)
    body = c.get("/ai-usage").json()
    assert body["calls"] == 0 and body["by_line"] == [] and body["budget"]["state"] == "unlimited"
    assert c.get("/ai-usage/budget").json()["monthly_cap_usd"] is None


def test_store_adapters_feed_metering_and_the_budget_gate(engine, tenants):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Message, Usage
    from ai.core.metering import MeteredLLM
    from store import ai_usage as au
    from store import tenant_session
    ask = [Message(role="user", text="why e21")]
    llm = FakeLLM([LLMResponse(text="ok", usage=Usage(1000, 200), model="claude-haiku-5-5")])
    with tenant_session(engine, *tenants[1]) as s:
        au.set_budget(s, monthly_cap_usd=Decimal("0.01"))
        m = routes.metered(llm, s, feature="troubleshoot", now=lambda: NOW)
        assert m.complete(ask).text == "ok"
        assert au.summary(s, since=au.month_start(NOW), until=au.next_month_start(NOW)).model_calls >= 1
        spent = routes.metered(FakeLLM([]), s, feature="troubleshoot", now=lambda: datetime.now(timezone.utc))
        au.record(s, au.UsageIn(tenant_id=s.tenant_id, feature="x", model="m", input_tokens=1, output_tokens=1,
                                cost_usd=Decimal("5"), cache_hit=False, budget_fallback=False, latency_ms=1))
        assert spent.complete(ask).stop_reason == "budget_exhausted"
