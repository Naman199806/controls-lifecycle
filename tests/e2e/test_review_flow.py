"""E2E: lifecycle agent proposes (worker) -> review queue (API) -> person confirms -> shared catalog.

Scenario 1 runs everywhere with the in-memory store fakes. Scenario 2 runs the same flow against real
Postgres (STORE_TEST_DATABASE_URL or a pgvector testcontainer) with RLS, and skips without either.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

URL = "https://vendor.example/lifecycle/1756-L73"
QUOTE = "The 1756-L73 controller is discontinued as of 2023-01-01."
PAGE = f"Product notice. {QUOTE} Recommended successor: 1756-L83E."


def _reply(quote=QUOTE):
    from ai.core.llm import LLMResponse

    return LLMResponse(model="fake-model", text=json.dumps({
        "status": "discontinued", "status_date": "2023-01-01", "successor_catalog_numbers": ["1756-L83E"],
        "source_url": URL, "supporting_quote": quote, "confidence": 0.9}))


@pytest.fixture
def research(monkeypatch):
    """Run the worker job in-process with a scripted LLM and a synthetic vendor page."""
    from ai.core.fake import FakeLLM
    from ai.features.lifecycle_research import FetchedPage
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps, jobs_lifecycle

    class Pages:
        def fetch(self, url):
            return FetchedPage(url, 200, PAGE, datetime.now(timezone.utc))

    set_store(MemoryJobStore())

    def run(tenant_id, user_id, quote=QUOTE):
        deps.configure(llm_factory=lambda: FakeLLM([_reply(quote)]), fetcher=Pages())
        out = jobs_lifecycle.refresh_lifecycle_into_review.apply(kwargs=dict(
            catalog_number="1756-L73", manufacturer="Rockwell Automation", candidate_urls=[URL],
            user_id=str(user_id), request_id="req-e2e", tenant_id=str(tenant_id)))
        assert out.get() == {"ok": True}

    yield run
    deps.configure()
    set_store(None)


# --------------------------------------------------------------------------- scenario 1: in-memory


def test_review_flow_in_memory(monkeypatch, research):
    import store
    from test_review import SCOPES, FakeCatalog, FakeExtractions, FakeService
    from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal
    from worker import jobs_lifecycle

    from api.routes import review

    install_fake_store(monkeypatch)
    ex, cat = FakeExtractions(), FakeCatalog()
    monkeypatch.setattr(store, "extractions", ex)
    monkeypatch.setattr(store, "catalog", cat)
    monkeypatch.setattr(jobs_lifecycle, "_store_engine", lambda: object())

    @contextmanager
    def svc(engine):
        s = FakeService()
        yield s
        for kind, row in s.pending:
            (cat.lifecycle if kind == "lifecycle" else cat.links).append(row)

    monkeypatch.setattr(store, "service_session", svc)
    client, who = make_client(review.router)
    who.current = principal(scopes=SCOPES)

    research(TENANT_A, USER_A)
    research(TENANT_A, USER_A, quote="The 1756-L73 is discontinued, trust me.")  # fails verification
    items = client.get("/review/pending").json()["items"]
    good = next(i for i in items if i["verified"])
    bad = next(i for i in items if not i["verified"])

    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get("/review/pending").json()["items"] == []
    assert client.post(f"/review/{good['id']}/confirm").status_code == 404

    who.current = principal(scopes=SCOPES)
    assert client.post(f"/review/{bad['id']}/confirm").status_code == 409
    assert client.post(f"/review/{bad['id']}/reject", json={"reason": "quote not on page"}).status_code == 200
    r = client.post(f"/review/{good['id']}/confirm")
    assert r.status_code == 200, r.text
    assert [(x.status, x.source_url) for x in cat.lifecycle] == [("discontinued", URL)]
    assert r.json()["confirmed_by"] == USER_A
    assert client.get("/review/pending").json()["items"] == []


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
        for f in sorted(MIGRATIONS.glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute(GRANTS)
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def _tenant(engine, name):
    from sqlalchemy import text

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("update tenant_ai_setting set ai_off = false where tenant_id = :t"), {"t": tid})  # a company that turned AI on (new ones start off, 0323)
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


def test_review_flow_real_postgres(engine, monkeypatch, research):
    from sqlalchemy import text
    from test_review import SCOPES
    from v3_harness import make_client, principal
    from worker import jobs_lifecycle

    from api.routes import review

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(jobs_lifecycle, "_store_engine", lambda: engine)
    (ta, ua), (tb, ub) = _tenant(engine, "Review A"), _tenant(engine, "Review B")
    client, who = make_client(review.router)
    who.current = principal(tenant=ta, user=ua, scopes=SCOPES)

    research(ta, ua)
    research(ta, ua, quote="The 1756-L73 is discontinued, trust me.")
    items = client.get("/review/pending").json()["items"]
    assert len(items) == 2 and all(i["source_kind"] == "web_page" for i in items)
    good = next(i for i in items if i["verified"])
    bad = next(i for i in items if not i["verified"])
    assert {e["kind"] for e in good["evidence"]} == {"text_span", "url"}

    who.current = principal(tenant=tb, user=ub, scopes=SCOPES)  # RLS hides tenant A's queue
    assert client.get("/review/pending").json()["items"] == []
    assert client.post(f"/review/{good['id']}/confirm").status_code == 404

    who.current = principal(tenant=ta, user=ua, scopes=SCOPES)
    assert client.post(f"/review/{bad['id']}/confirm").status_code == 409
    r = client.post(f"/review/{bad['id']}/reject", json={"reason": "quote not on page"})
    assert r.status_code == 200 and r.json()["review_reason"] == "quote not on page"

    r = client.post(f"/review/{good['id']}/confirm")
    assert r.status_code == 200, r.text
    rec_id = r.json()["lifecycle_record_id"]
    with engine.begin() as conn:
        row = conn.execute(text(
            "select lr.status, lr.source_url, cp.catalog_number from lifecycle_record lr "
            "join catalog_part cp on cp.id = lr.catalog_part_id where lr.id = :i"), {"i": rec_id}).one()
        assert tuple(row) == ("discontinued", URL, "1756-L73")
        x = conn.execute(text("select status, reviewed_by, target_id from extraction where id = :i"),
                         {"i": good["id"]}).one()
        assert (x.status, str(x.reviewed_by), str(x.target_id)) == ("confirmed", ua, rec_id)
        links = conn.execute(text("select kind, source_url from successor_link sl join catalog_part cp "
                                  "on cp.id = sl.to_part_id where cp.catalog_number = '1756-L83E'")).all()
        assert [tuple(link) for link in links] == [("needs_migration", URL)]
        assert conn.execute(text("select count(*) from lifecycle_record")).scalar_one() == 1
    assert client.post(f"/review/{good['id']}/confirm").status_code == 409
