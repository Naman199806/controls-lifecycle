"""E2E (brief 65): the whole plant, not only the controls cabinet.

Scenario 1 (no database): the equipment taxonomy -> a compressor's CMMS work orders (parser) -> failure
history -> machine-level risk with cited reasons (rules), rolled up next to a PLC module's score.
Scenario 2 (real Postgres via STORE_TEST_DATABASE_URL or a testcontainer; skips otherwise): the service
role records a compressor model as an `equipment` catalog part with a lifecycle fact and a successor, a
tenant creates the machine with category `compressor`, reads that lifecycle back and scores it.

Read-only toward plant systems; synthetic data only; no LLM, no network.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)
GA37_SRC = "https://vendor.example.com/compressors/ga37/lifecycle"
GA37_NEXT_SRC = "https://vendor.example.com/compressors/ga37/successor"
FILTER_SRC = "https://vendor.example.com/parts/1613-6105-00"

WORK_ORDERS = """Ticket,Opened,Closed,Machine,Part,Notes,Kind,Minutes down
C-101,2025-03-02,2025-03-02,Main air compressor,,High discharge temperature trip,repair,240
C-102,2025-09-14,2025-09-15,Main air compressor,1613-6105-00,Air filter clogged,corrective,180
C-103,2026-02-20,2026-02-20,Main air compressor,,Annual service,preventive,300
C-104,2026-06-01,2026-06-02,Main air compressor,,Motor bearing noise,breakdown,600
C-105,2023-01-05,2023-01-05,Main air compressor,,Outside the window,repair,999
"""
GENERIC_MAP = {"external_id": "Ticket", "opened_at": "Opened", "closed_at": "Closed",
               "asset_ref": "Machine", "part_ref": "Part", "description": "Notes", "type": "Kind",
               "downtime_minutes": "Minutes down"}


def _compressor_history(tmp_path):
    from parser.workorders import import_work_orders_csv

    from rules import failure_history

    csv = tmp_path / "cmms-export.csv"
    csv.write_text(WORK_ORDERS, encoding="utf-8")
    result = import_work_orders_csv(csv, column_map=GENERIC_MAP)
    # Each order carries the file it came from, so the risk reason cites "<file> row <n> (<id>)".
    orders = [SimpleNamespace(**{k: getattr(o, k) for k in ("opened_at", "downtime_minutes", "source_row",
                                                            "external_id", "is_failure")}, source_file=csv.name)
              for o in result.orders if o.asset_ref == "Main air compressor"]
    return failure_history(orders, as_of=AS_OF)


def test_compressor_scored_next_to_plc_module(tmp_path):
    from parser import Device, Match

    from rules import score_device, score_machine
    # Not yet exported from `rules` (see PR integration notes).
    from rules.risk import KeyPart, score_equipment
    from rules.taxonomy import default_taxonomy, require_machine_category

    tax = default_taxonomy()
    assert require_machine_category("Compressor") == "compressor"
    assert tax.machine_label("compressor") == "Air compressor or dryer"
    assert tax.part_label("equipment") == "Whole machine or unit"

    hist = _compressor_history(tmp_path)
    assert hist.failures == 3  # the preventive service and the 2023 ticket do not count
    assert hist.downtime_minutes == 240 + 180 + 600

    comp = score_equipment(
        "Main air compressor", "GA37", "active_mature", lifecycle_source=GA37_SRC,
        key_parts=[KeyPart(catalog_number="1613-6105-00", description="Air filter element",
                           lifecycle_status="active", lifecycle_source=FILTER_SRC, qty_on_shelf=0),
                   KeyPart(catalog_number="1622-0655-00", description="Oil separator",
                           lifecycle_status="discontinued", lifecycle_source=None, qty_on_shelf=1)],
        machine_criticality=4, downtime_cost_per_hour=15000, failure_history=hist)
    reasons = {f.name: f.reason for f in comp.factors}
    # lifecycle 10 + key parts (5 + 3) + downtime 5 + failures 10 + failure downtime 5 = 38; x1.2 = 46
    assert comp.score == 46 and comp.band == "medium"
    assert GA37_SRC in reasons["lifecycle"]
    assert FILTER_SRC in reasons["key_parts"] and "storeroom count" in reasons["key_parts"]
    assert "cmms-export.csv row" in reasons["failure_frequency"]
    assert sum(f.points for f in comp.factors) == comp.score

    plc = Device(name="Local", catalog_number="1756-L61", series="B", raw_catalog_number="1756-L61/B",
                 vendor="Rockwell Automation", firmware="20.011", parent="Local", slot=0, address=None,
                 keying="ExactMatch", inhibited=False, is_controller=True)
    plc_score = score_device(plc, "discontinued",
                             Match(device_name="Local", catalog_number="1756-L61", series="B",
                                   match_type="no_spare", qty_available=0), 4)
    assert plc_score.score == 90  # (45 + 30) x 1.2: PLC scoring unchanged by brief 65

    plant = score_machine([plc_score, comp])
    assert plant.max_score == 90 and plant.device_count == 2
    assert plant.weights_version == comp.weights_version == "risk-1.1.0"
    assert any(d.device_name == "Main air compressor" for d in plant.top_drivers)


# --------------------------------------------------------------------------- real Postgres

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


def test_compressor_lifecycle_from_catalog_drives_its_risk(engine, tmp_path):
    from sqlalchemy import text

    from store import catalog, lines, machines, plants, service_session, tenant_session

    from rules.risk import score_equipment

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Equipment e2e') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})

    with service_session(engine) as s:  # confirmed facts only, each with its source
        rec = catalog.record_equipment_lifecycle(s, manufacturer="Atlas Copco", model="GA37",
                                                 status="end_of_life", source_url=GA37_SRC,
                                                 description="Oil-injected rotary screw compressor")
        nxt = catalog.ensure_equipment(s, "Atlas Copco", "GA37VSD+")
        catalog.link_successor(s, from_part_id=rec.catalog_part_id, to_part_id=nxt, kind="needs_rewire",
                               source_url=GA37_NEXT_SRC)

    with tenant_session(engine, tid, uid) as s:
        plant = plants.create(s, "Akron Assembly")
        line = lines.create(s, plant.id, "Utilities")
        comp = machines.create(s, line.id, "Main air compressor", category="compressor", criticality=4)
        machines.create(s, line.id, "Filler PLC cell", category="plc_cell", criticality=5)
        assert machines.category_counts(s, line.id) == {"compressor": 1, "plc_cell": 1}
        assert [m.name for m in machines.list(s, line.id, category="compressor").items] == [comp.name]

        eq = catalog.equipment_lifecycle(s, "Atlas Copco", "GA37")  # tenant read of the shared catalog
        assert eq is not None and eq.category == "equipment" and eq.latest is not None
        assert [x.source_url for x in eq.successors] == [GA37_NEXT_SRC]

    score = score_equipment(comp.name, eq.model, eq.latest.status, lifecycle_source=eq.latest.source_url,
                            machine_criticality=comp.criticality or 3, failure_history=_compressor_history(tmp_path))
    reasons = {f.name: f.reason for f in score.factors}
    assert GA37_SRC in reasons["lifecycle"] and "end of life" in reasons["lifecycle"]
    # lifecycle 30 + key parts 0 + failures 10 + failure downtime 5 = 45; x1.2 = 54
    assert score.score == 54 and score.band == "high"
