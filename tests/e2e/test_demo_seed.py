"""Demo seed: parses the synthetic demo files and is idempotent against real Postgres.

The DB scenario uses STORE_TEST_DATABASE_URL or a pgvector testcontainer; it skips
when neither is available.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"

_spec = importlib.util.spec_from_file_location("seed_demo", ROOT / "scripts" / "seed_demo.py")
seed_demo = importlib.util.module_from_spec(_spec)
sys.modules["seed_demo"] = seed_demo
_spec.loader.exec_module(seed_demo)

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


def test_demo_files_parse_with_real_parsers():
    data = seed_demo.load_demo_data()
    counts = {m[0]: len(m[3]) for specs in data.machines.values() for m in specs}
    assert counts == {"Filler": 5, "Capper": 3, "Labeler": 0, "Case Packer": 5, "Palletizer": 0}
    vendors = {d.vendor for specs in data.machines.values() for m in specs for d in m[3]}
    assert vendors <= {"Rockwell Automation", "Siemens", "Mitsubishi Electric"}
    assert len(data.items) == 8
    assert len(data.work_orders.orders) == 26 and not data.work_orders.rejected   # the story's 60 days of stops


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
    eng = make_engine(seed_demo._sqlalchemy_url(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        raw.execute(SUPABASE_SHIM)
        for f in sorted(MIGRATIONS.glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute(GRANTS)
    try:
        yield eng
    finally:
        eng.dispose()
        if container is not None:
            container.stop()


def _counts(engine) -> dict:
    t = {"t": seed_demo.DEMO_TENANT_ID}
    with engine.begin() as c:
        return {tbl: c.execute(text(f"select count(*) from {tbl} where tenant_id = :t"), t).scalar()
                for tbl in ("plant", "line", "machine", "device", "storeroom",
                            "storeroom_item", "extraction", "work_order")}


def test_seed_twice_creates_no_duplicates(engine):
    first = seed_demo.seed(engine)
    assert first["created"] is True
    after_first = _counts(engine)
    assert after_first == {"plant": 1, "line": 1, "machine": 5, "device": 13, "storeroom": 1,
                           "storeroom_item": 8, "extraction": 2, "work_order": 26}
    assert first["work_orders_matched"] == 26        # CMMS asset = machine name: every stop lands on its machine

    second = seed_demo.seed(engine)
    assert second["created"] is False
    assert second["plant_id"] == first["plant_id"]
    assert _counts(engine) == after_first


def test_seed_proposals_are_pending_review(engine):
    from store import extractions, tenant_session
    seed_demo.seed(engine)
    with tenant_session(engine, seed_demo.DEMO_TENANT_ID, seed_demo.DEMO_USER_ID) as s:
        pending = extractions.list_pending(s).items
    assert {p.payload["catalog_number"] for p in pending} == {"1756-ENBT", "1756-L61"}


def test_reset_reseeds_from_scratch(engine):
    before = seed_demo.seed(engine)
    after = seed_demo.seed(engine, do_reset=True)
    assert after["created"] is True
    assert after["plant_id"] != before["plant_id"]
    assert _counts(engine)["plant"] == 1


def test_the_demo_company_has_ai_on_and_a_reseed_respects_a_person(engine):
    """Brief 323: new companies start with AI off; the demo company stays on unless somebody turned it off."""
    from store import ai_switch, service_session, tenant_session

    def off():
        with service_session(engine) as s:
            return ai_switch.is_off(s, seed_demo.DEMO_TENANT_ID)

    seed_demo.seed(engine)
    assert off() is False
    with tenant_session(engine, seed_demo.DEMO_TENANT_ID, seed_demo.DEMO_USER_ID) as s:
        ai_switch.put(s, True)
    seed_demo.seed(engine)
    assert off() is True
