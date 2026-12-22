"""E2E: catalog bootstrap CLI -> polite fetch -> worker research job -> review queue. Never the catalog.

Synthetic vendor pages, a scripted model, no network. Scenario 1 uses in-memory store fakes;
scenario 2 runs against real Postgres (STORE_TEST_DATABASE_URL or a pgvector testcontainer) and
skips without either.
"""
from __future__ import annotations

import io
import json
import os
import re
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
if str(ROOT) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(ROOT))

ROCKWELL = "https://www.rockwellautomation.com/en-us/products/details.{}.html"
MODEL = "claude-sonnet-5-5"  # priced in the default table, so the cap is enforceable


def page_for(cat: str) -> str:
    return (f"{cat} product details. The {cat} module is discontinued as of 2024-01-31. "
            f"Recommended successor: {cat}K.")


class VendorWeb:
    """Synthetic rockwellautomation.com: a product page per catalog number, permissive robots.txt."""

    def __init__(self):
        self.calls: list[str] = []

    def fetch(self, url):
        from ai.features.lifecycle_research import FetchedPage

        self.calls.append(url)
        now = datetime.now(timezone.utc)
        if url.endswith("/robots.txt"):
            return FetchedPage(url, 200, "User-agent: *\nDisallow: /search\n", now)
        m = re.fullmatch(r"https://www\.rockwellautomation\.com/en-us/products/details\.(.+)\.html", url)
        if not m:
            raise AssertionError(f"unexpected fetch {url}")
        return FetchedPage(url, 200, page_for(m.group(1)), now)


class ScriptedModel:
    """Answers from the prompt like a careful model would: verbatim quote, cited URL, usage reported."""

    def __init__(self):
        self.calls = 0

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        self.calls += 1
        prompt = messages[-1].text
        cat = re.search(r"Catalog number: (\S+)", prompt).group(1)
        url = re.search(r"### SOURCE (\S+)", prompt).group(1)
        return LLMResponse(model=MODEL, usage=Usage(2000, 150), text=json.dumps({
            "status": "discontinued", "status_date": "2024-01-31", "successor_catalog_numbers": [f"{cat}K"],
            "source_url": url, "supporting_quote": f"The {cat} module is discontinued as of 2024-01-31.",
            "confidence": 0.9}))


class Docs:
    def __init__(self):
        self.blobs = {}

    def put(self, ref, tenant_id, data):
        self.blobs[(tenant_id, ref)] = data

    def get(self, ref, tenant_id):
        from jobqueue.errors import DocumentNotFound

        if (tenant_id, ref) not in self.blobs:
            raise DocumentNotFound("missing")
        return self.blobs[(tenant_id, ref)]


def bootstrap(argv, *, web, model, confirmed=None, docs=None):
    from scripts.catalog_bootstrap import cli

    out = io.StringIO()
    wiring = cli.Wiring(llm_factory=lambda: model, web=web, documents=docs or Docs(), confirmed=confirmed,
                        clock=lambda: 0.0, sleep=lambda s: None)
    code = cli.main(argv, wiring, out=out)
    return code, out.getvalue()


@pytest.fixture(autouse=True)
def env(monkeypatch):
    from worker import deps

    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", MODEL)
    monkeypatch.delenv("AI_PRICE_TABLE", raising=False)
    yield
    deps.configure()
    from jobqueue.status import set_store
    set_store(None)


# --------------------------------------------------------------------------- scenario 1: in-memory

TENANT = "00000000-0000-0000-0000-0000000000e1"
USER = "00000000-0000-0000-0000-0000000000e2"


@pytest.fixture
def fake_store(monkeypatch):
    import store
    from worker import jobs_lifecycle

    state = SimpleNamespace(proposals=[], call_log=[], catalog_writes=[])

    @contextmanager
    def tenant_session(engine, tenant_id, user_id):
        yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id)

    @contextmanager
    def service_session(engine):
        yield SimpleNamespace(role="service")

    class Extractions:
        def propose(self, s, **kw):
            state.proposals.append(dict(tenant_id=s.tenant_id, **kw))
            return SimpleNamespace(id=uuid.uuid4())

    class CallLog:
        def record(self, s, **kw):
            state.call_log.append(kw)
            return uuid.uuid4()

    class Catalog:
        def __getattr__(self, name):
            state.catalog_writes.append(name)
            raise AssertionError(f"bootstrap touched store.catalog.{name}")

    monkeypatch.setattr(jobs_lifecycle, "_store_engine", lambda: object())
    monkeypatch.setattr(store, "tenant_session", tenant_session)
    monkeypatch.setattr(store, "service_session", service_session)
    monkeypatch.setattr(store, "extractions", Extractions())
    monkeypatch.setattr(store, "llm_call_log", CallLog())
    monkeypatch.setattr(store, "catalog", Catalog())
    return state


def live(cp, *extra):
    return ["--vendor", "rockwell", "--yes-spend", "--tenant-id", TENANT, "--user-id", USER,
            "--checkpoint", str(cp), *extra]


def test_dry_run_then_capped_batch_then_resume(fake_store, tmp_path):
    web, model, docs = VendorWeb(), ScriptedModel(), Docs()
    confirmed = lambda vendor: {"1756-L61"}  # noqa: E731 - already in the catalog: skipped
    cp = tmp_path / "cp.jsonl"

    code, out = bootstrap(["--vendor", "rockwell", "--limit", "3", "--checkpoint", str(cp)],
                          web=web, model=model, confirmed=confirmed)
    assert code == 0 and "DRY RUN" in out and "1 already confirmed" in out
    assert web.calls == [] and model.calls == 0 and not cp.exists()

    code, out = bootstrap(live(cp, "--limit", "3", "--max-spend-usd", "1"),
                          web=web, model=model, confirmed=confirmed, docs=docs)
    assert code == 0, out
    assert "3 proposals waiting in the review queue" in out
    researched = [p["payload"]["catalog_number"] for p in fake_store.proposals]
    assert researched == ["1756-L62", "1756-L63", "1756-L64"]
    for p in fake_store.proposals:  # proposals with quote + source, never catalog writes
        assert p["tenant_id"] == TENANT and p["source_kind"] == "web_page"
        assert p["target_table"] == "lifecycle_record" and p["payload"]["verified"] is True
        cat = p["payload"]["catalog_number"]
        assert p["payload"]["source_url"] == ROCKWELL.format(cat)
        assert p["payload"]["successor_catalog_numbers"] == [f"{cat}K"]
        assert [e.kind for e in p["evidence"]] == ["text_span", "url"]
    assert fake_store.catalog_writes == []
    assert [r["feature"] for r in fake_store.call_log] == ["lifecycle_research"] * 3
    assert all(r["model"] == MODEL and r["cost_usd"] > 0 for r in fake_store.call_log)
    assert web.calls.count("https://www.rockwellautomation.com/robots.txt") == 1
    assert len(docs.blobs) == 3  # pages cached under the bootstrap tenant
    lines = [json.loads(x) for x in cp.read_text().splitlines()]
    assert [x["outcome"] for x in lines] == ["proposed"] * 3

    # A second run without --resume refuses to clobber the batch.
    code, out = bootstrap(live(cp, "--limit", "2", "--max-spend-usd", "1"), web=web, model=model,
                          confirmed=confirmed, docs=docs)
    assert code == 2 and "--resume" in out

    code, out = bootstrap(live(cp, "--limit", "2", "--max-spend-usd", "1", "--resume"), web=web, model=model,
                          confirmed=confirmed, docs=docs)
    assert code == 0 and "3 done in checkpoint" in out
    assert [p["payload"]["catalog_number"] for p in fake_store.proposals][3:] == ["1756-L65", "1756-L71"]
    assert model.calls == 5


def test_hard_budget_stop(fake_store, tmp_path):
    from scripts.catalog_bootstrap.budget import part_cost_bounds
    from ai.evals.cost import DEFAULT_PRICES

    _, worst = part_cost_bounds(1, "1756-L62", "Rockwell Automation", DEFAULT_PRICES[MODEL])
    cap = worst * 1.5
    web, model = VendorWeb(), ScriptedModel()
    cp = tmp_path / "cp.jsonl"
    code, out = bootstrap(live(cp, "--limit", "20", "--max-spend-usd", f"{cap:.6f}"), web=web, model=model,
                          confirmed=lambda v: set())
    assert code == 0 and "Stopped: the spend cap" in out
    assert 1 <= model.calls < 20
    spent = sum(json.loads(x)["cost_usd"] for x in cp.read_text().splitlines())
    assert spent <= cap
    assert sum(r["cost_usd"] for r in fake_store.call_log) == pytest.approx(spent, abs=1e-5)

    # Resuming with the same cap does not reset the budget: nothing more is spent.
    calls = model.calls
    code, out = bootstrap(live(cp, "--limit", "20", "--max-spend-usd", f"{cap:.6f}", "--resume"), web=web,
                          model=model, confirmed=lambda v: set())
    assert code == 0 and model.calls == calls and "Stopped" in out


# --------------------------------------------------------------------------- scenario 2: real Postgres

SUPABASE_SHIM = """
create schema if not exists auth;
create table if not exists auth.users (id uuid primary key);
create or replace function auth.uid() returns uuid language sql stable as $$
  select nullif(current_setting('request.jwt.claims', true)::json->>'sub', '')::uuid
$$;
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    create role authenticated nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then
    create role service_role nologin bypassrls;
  end if;
end $$;
grant usage on schema auth to authenticated, service_role;
grant execute on function auth.uid() to authenticated, service_role;
"""

GRANTS = """
grant usage on schema public to authenticated, service_role;
grant all on all tables in schema public to authenticated, service_role;
grant all on all sequences in schema public to authenticated, service_role;
grant execute on all functions in schema public to authenticated, service_role;
"""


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
        raw.execute(SUPABASE_SHIM)
        if conn.exec_driver_sql("select to_regclass('public.tenant')").scalar() is None:
            for f in sorted(MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
        raw.execute(GRANTS)
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def test_bootstrap_real_postgres(engine, monkeypatch, tmp_path):
    from sqlalchemy import text

    import store
    from worker import jobs_lifecycle

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Catalog curation') returning id")).scalar_one()
        conn.execute(text("update tenant_ai_setting set ai_off = false where tenant_id = :t"), {"t": tid})  # a company that turned AI on (new ones start off, 0323)
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    with store.service_session(engine) as s:  # one part is already confirmed in the shared catalog
        store.catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number="1756-L61",
                                       status="discontinued", source_url=ROCKWELL.format("1756-L61"))
        before = {r for r in s.conn.execute(text("select id from lifecycle_record")).scalars()}

    url = engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(jobs_lifecycle, "_store_engine", lambda: engine)
    web, model = VendorWeb(), ScriptedModel()
    from scripts.catalog_bootstrap import cli

    out = io.StringIO()
    code = cli.main(["--vendor", "rockwell", "--limit", "2", "--max-spend-usd", "1", "--yes-spend",
                     "--tenant-id", str(tid), "--user-id", str(uid), "--database-url", url,
                     "--checkpoint", str(tmp_path / "cp.jsonl")],
                    cli.Wiring(llm_factory=lambda: model, web=web, documents=Docs(),
                               clock=lambda: 0.0, sleep=lambda s: None), out=out)
    assert code == 0, out.getvalue()
    assert "1 already confirmed" in out.getvalue()

    with store.tenant_session(engine, tid, uid) as s:
        rows = s.conn.execute(text(
            "select payload->>'catalog_number' as cat, status, source_kind, target_table from extraction "
            "where tenant_id = :t order by created_at"), {"t": tid}).all()
        evidence = s.conn.execute(text("select kind from evidence where tenant_id = :t"), {"t": tid}).scalars().all()
        calls = s.conn.execute(text("select feature, model, cost_usd from llm_call_log where tenant_id = :t"),
                               {"t": tid}).all()
    assert [(r.cat, r.status, r.source_kind, r.target_table) for r in rows] == [
        ("1756-L62", "proposed", "web_page", "lifecycle_record"),
        ("1756-L63", "proposed", "web_page", "lifecycle_record")]
    assert sorted(evidence) == ["text_span", "text_span", "url", "url"]
    assert [(c.feature, c.model) for c in calls] == [("lifecycle_research", MODEL)] * 2
    assert all(float(c.cost_usd) > 0 for c in calls)
    with store.service_session(engine) as s:  # nothing confirmed: the catalog did not change
        after = {r for r in s.conn.execute(text("select id from lifecycle_record")).scalars()}
    assert after == before
