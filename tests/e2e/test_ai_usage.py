"""E2E (brief 130): every AI answer is metered, a repeat question is free until a source changes, one company never gets
another's cached answer, and a spent monthly budget turns AI answers into search results with citations while the
cached ones keep working. A seeded month gives the per-line cost quoted in docs/ai-costs.md.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). The model is ``ai.core.fake.FakeLLM``:
no network, no LLM. Usage goes through ``MeteredLLM`` -> the store adapters in ``api.routes.ai_usage`` -> ``ai_usage``;
the admin page's numbers come from ``GET /ai-usage``.
"""
from __future__ import annotations

import os
import re
import sys
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read"})
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
DOCS = ROOT / "docs" / "ai-costs.md"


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
        if raw.execute("select to_regclass('public.ai_usage')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0059 existed
                files = [MIGRATIONS / "0059_ai_usage.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def make_tenant(engine, name: str):
    with engine.begin() as conn:
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


@pytest.fixture
def client(engine, monkeypatch):
    from api.routes import ai_usage as routes
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_ai_usage_now] = lambda: NOW
    return c, who, principal


def reply(text_: str):
    from ai.core.llm import LLMResponse, Usage
    return LLMResponse(text=text_, usage=Usage(2000, 500), model="claude-sonnet-5-5")   # $0.0135 per call


def ask(c, q, sources):
    from ai.core.llm import Message
    return c.complete_cached([Message(role="user", text=q)], question=q, sources=sources)


def test_metered_cached_budgeted_answers_end_to_end(engine, client):
    from ai.core.cache import CachedLLM, InMemoryAnswerCache, SourceRef
    from ai.core.fake import FakeLLM
    from ai.core.metering import SearchHit, fallback_from_search
    from api.routes import ai_usage as routes
    from store import lines, plants, tenant_session

    c, who, principal = client
    ta, tb = make_tenant(engine, "AI E2E A"), make_tenant(engine, "AI E2E B")
    cache = InMemoryAnswerCache()                       # one process-wide cache, shared by both companies
    manual = SourceRef("manual:d1:p12", "rev-1")
    with tenant_session(engine, *ta) as s:
        line = lines.create(s, plants.create(s, "AI E2E plant").id, "Capper line")

    def wrapped(s, llm, tenant_line=None):
        return CachedLLM(routes.metered(llm, s, feature="troubleshoot", line_id=tenant_line, now=lambda: NOW), cache)

    # 1. company A asks: one model call, recorded under its feature and line.
    la = FakeLLM([reply("Clear the starwheel."), reply("Clear the starwheel, then check the new guard.")])
    with tenant_session(engine, *ta) as s:
        assert ask(wrapped(s, la, line.id), "Why is E21 on?", [manual]).text == "Clear the starwheel."
    # 2. the same question again is free: no second model call, a cache hit is recorded.
    with tenant_session(engine, *ta) as s:
        assert ask(wrapped(s, la, line.id), "why is e21 on", [manual]).text == "Clear the starwheel."
    assert len(la.calls) == 1
    # 3. the manual page changed revision: the entry is dead, the model is asked again.
    with tenant_session(engine, *ta) as s:
        again = ask(wrapped(s, la, line.id), "Why is E21 on?", [SourceRef("manual:d1:p12", "rev-2")])
    assert again.text.endswith("new guard.") and len(la.calls) == 2
    # 4. company B asks the identical question: it never sees A's cached answer.
    lb = FakeLLM([reply("B's own answer.")])
    with tenant_session(engine, *tb) as s:
        assert ask(wrapped(s, lb), "Why is E21 on?", [manual]).text == "B's own answer."
    assert len(lb.calls) == 1

    # 5. the admin page: cost per line and feature, cache hit rate, latency; B sees only its own.
    who.current = principal(tenant=ta[0], user=ta[1], scopes=SCOPES)
    page = c.get("/ai-usage").json()
    assert (page["calls"], page["model_calls"], page["cache_hits"]) == (3, 2, 1)
    assert page["cache_hit_rate"] == pytest.approx(1 / 3) and page["cost_usd"] == pytest.approx(0.027)
    assert page["by_feature"][0]["feature"] == "troubleshoot"
    assert [(x["line_id"], x["name"]) for x in page["by_line"]][0] == (str(line.id), "Capper line")
    who.current = principal(tenant=tb[0], user=tb[1], scopes=SCOPES)
    assert c.get("/ai-usage").json()["calls"] == 1

    # 6. A sets a budget just above what it spent: warn at 80%, then spent at 100% -> sources only, no generated text.
    who.current = principal(tenant=ta[0], user=ta[1], scopes=SCOPES)
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 0.03}).json()["state"] == "warn"      # 0.027 / 0.03 = 90%
    never = FakeLLM([])                                  # a call to this would raise: the model must not be reached
    warned = FakeLLM([reply("Reset with the HMI button.")])
    with tenant_session(engine, *ta) as s:               # at 90% the model is still called (warning only)
        assert ask(wrapped(s, warned, line.id), "How do I reset the HMI?", [manual]).text.startswith("Reset")
    assert c.get("/ai-usage/budget").json()["state"] == "exhausted"
    with tenant_session(engine, *ta) as s:
        out = ask(wrapped(s, never, line.id), "A brand new question?", [manual])
        assert out.text == "" and out.stop_reason == "budget_exhausted" and never.calls == []
        shown = fallback_from_search([SearchHit("manual:d1:p12", "SC-400 manual p.12", "E21 Capper jam.")])
        assert shown.generated_text is None and shown.citations[0].id == "manual:d1:p12"
        # a question already answered is still served from the cache, free, even with the budget spent
        assert ask(wrapped(s, never, line.id), "why is e21 on", [SourceRef("manual:d1:p12", "rev-2")]).text.endswith("guard.")
    assert never.calls == []
    page = c.get("/ai-usage").json()
    assert page["fallbacks"] >= 1 and page["budget"]["state"] == "exhausted"
    assert "search results" in page["budget"]["message"]


# ---- a seeded month: the numbers in docs/ai-costs.md -----------------------------------------------------

# feature, model, calls per month on a typical line, input tokens, output tokens, cache hit rate, p50 ms of a model call
MONTH = [
    ("troubleshoot", "claude-sonnet-5-5", 400, 3500, 500, 0.30, 4200),
    ("line_assistant", "claude-sonnet-5-5", 150, 2500, 400, 0.20, 3600),
    ("copilot", "claude-sonnet-5-5", 60, 6000, 800, 0.10, 7500),
    ("nameplate", "claude-haiku-5-5", 120, 1500, 150, 0.00, 1400),
    ("voice", "claude-haiku-5-5", 250, 800, 120, 0.25, 900),
    ("sop_draft", "claude-haiku-5-5", 30, 3000, 900, 0.00, 3800),
    ("shift_report", "claude-haiku-5-5", 30, 2200, 600, 0.00, 2600),
]
LINES = [("Filling line", 1.0), ("Capper line", 0.6), ("Packaging line", 1.5)]      # relative activity


def seed_month(s, factor: float, line_id):
    from ai.evals.cost import estimate_cost
    from ai.core.llm import Usage
    from store import ai_usage as au
    for feature, model, calls, tin, tout, hit_rate, ms in MONTH:
        n = round(calls * factor)
        hits = round(n * hit_rate)
        cost = Decimal(str(round(estimate_cost(Usage(tin, tout), model), 6)))
        for i in range(n):
            hit = i < hits
            au.record(s, au.UsageIn(
                tenant_id=s.tenant_id, feature=feature, model=model, input_tokens=0 if hit else tin,
                output_tokens=0 if hit else tout, cost_usd=Decimal(0) if hit else cost, cache_hit=hit,
                budget_fallback=False, latency_ms=3 if hit else ms, at=NOW.replace(day=1 + i % 28), line_id=line_id))


def test_seeded_month_per_line_cost_matches_the_docs(engine, client):
    from store import ai_usage as au
    from store import lines, plants, tenant_session
    c, who, principal = client
    tenant = make_tenant(engine, "AI E2E month")
    with tenant_session(engine, *tenant) as s:
        plant = plants.create(s, "Seeded plant")
        for name, factor in LINES:
            seed_month(s, factor, lines.create(s, plant.id, name).id)
    who.current = principal(tenant=tenant[0], user=tenant[1], scopes=SCOPES)
    page = c.get("/ai-usage").json()
    per_line = {x["name"]: x for x in page["by_line"]}
    typical = per_line["Filling line"]["cost_usd"]
    assert typical == pytest.approx(sum(
        round(calls) * (1 - hit) * (tin * (3.0 if "sonnet" in m else 1.0) + tout * (15.0 if "sonnet" in m else 5.0)) / 1e6
        for _f, m, calls, tin, tout, hit, _ms in MONTH), rel=0.02)
    assert [x["name"] for x in page["by_line"]] == ["Packaging line", "Filling line", "Capper line"]
    assert page["cache_hits"] > 0 and 0 < page["cache_hit_rate"] < 1 and page["p50_ms"] and page["p95_ms"] >= page["p50_ms"]

    # docs/ai-costs.md quotes these figures; if the seed or the prices change, the doc must be redone.
    doc = DOCS.read_text(encoding="utf-8")
    for name, _ in LINES:
        row = re.search(rf"\|\s*{name}\s*\|\s*\$([\d.]+)\s*\|", doc)
        assert row, f"docs/ai-costs.md has no row for {name}"
        assert float(row.group(1)) == pytest.approx(round(per_line[name]["cost_usd"], 2), abs=0.005), name
    assert f"${page['cost_usd']:.2f}" in doc
