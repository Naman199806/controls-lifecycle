"""Database fixtures: a real Postgres 16 (pgvector) with migrations 0001-0003 and two tenants.

Uses ``STORE_TEST_DATABASE_URL`` if set (a throwaway database you own), otherwise starts
``pgvector/pgvector:pg16`` with testcontainers. If neither is available, DB tests skip.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from store import make_engine, service_session, tenant_session

MIGRATIONS = Path(__file__).resolve().parents[3] / "db" / "migrations"

# Minimal stand-in for the Supabase objects 0001 depends on.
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


def _psycopg_url(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="session")
def db_url():
    env = os.environ.get("STORE_TEST_DATABASE_URL")
    if env:
        yield _psycopg_url(env)
        return
    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError:
        pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
    try:
        container = PostgresContainer("pgvector/pgvector:pg16")
        container.start()
    except Exception as e:  # docker missing, daemon down, image pull blocked...
        pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
    try:
        yield _psycopg_url(container.get_connection_url())
    finally:
        container.stop()


class Tenant:
    def __init__(self, tenant_id: uuid.UUID, user_id: uuid.UUID):
        self.tenant_id = tenant_id
        self.user_id = user_id


@pytest.fixture(scope="session")
def engine(db_url):
    eng = make_engine(db_url)
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        raw.execute(SUPABASE_SHIM)
        for f in sorted(MIGRATIONS.glob("000[123]_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute(GRANTS)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Tenant A", "Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) "
                              "values (:t, :u, 'owner')"), {"t": tid, "u": uid})
            out.append(Tenant(tid, uid))
    return out


@pytest.fixture
def a(engine, tenants):
    """Open a session as tenant A: ``with a() as s: ...``."""
    t = tenants[0]
    return lambda: tenant_session(engine, t.tenant_id, t.user_id)


@pytest.fixture
def b(engine, tenants):
    t = tenants[1]
    return lambda: tenant_session(engine, t.tenant_id, t.user_id)


@pytest.fixture
def svc(engine):
    return lambda: service_session(engine)
