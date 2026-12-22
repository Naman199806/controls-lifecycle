"""E2E (brief 105): move one line from a CMMS + an MES to Racklore, read-only, through the migration center.

Two scenarios:
  * always (CI): a plant whose CMMS and MES data sit in a SQL database behind Power BI (SQLite stands in).
    The on-site collector runs allow-listed SELECT queries with a read-only connection and drops CSV ->
    the migration center detects the source profile and columns -> dry run (counts, duplicates, unmatched
    machines, rejected rows; nothing written) -> after the import, a later export is reconciled (the new
    work order is reported missing until the re-sync). A write attempt is refused at every layer.
  * with STORE_TEST_DATABASE_URL: the same line pilot through the API on Postgres with RLS (migration 0038):
    project for a Maximo export + an Ignition MES CSV for one line -> save the mapping template -> dry run ->
    import through the existing importers -> phase walk -> parallel re-sync shows the reconciliation ->
    progress -> optional cut-over checklist -> another tenant sees none of it.
No network, no LLM; nothing is written to the CMMS, the MES or the database it reads.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FX = ROOT / "packages" / "parser" / "tests" / "migration" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global RECENT_DAY, RECENT
    RECENT_DAY = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    RECENT = f"{RECENT_DAY} 08:00"


# ---- always: SQL behind Power BI -> collector -> migration center (no database server) -----

@pytest.fixture()
def plant_db(tmp_path: Path) -> Path:
    path = tmp_path / "powerbi_source.db"
    con = sqlite3.connect(path)
    con.executescript("""
        create table wo (wo_number text, asset text, opened text, closed text, title text, wo_type text);
        insert into wo values ('W-1', 'Filler PLC cell', '2026-10-01 08:00', '2026-10-01 09:00', 'Jam', 'CM'),
                              ('W-2', 'Capper press', '2026-10-03 10:00', '2026-10-03 10:30', 'Lube', 'PM'),
                              ('W-3', 'Ghost machine', '2026-10-04 10:00', '', 'Unknown asset', 'CM'),
                              ('W-4', 'Capper press', '', '', 'No open date', 'CM');
        create table stops (line text, equipment text, start_time text, end_time text, reason text);
        insert into stops values ('Filler line 1', 'Filler PLC cell', '2026-11-30 06:40', '2026-11-30 07:05', 'Jam'),
                                 ('Filler line 1', 'Labeller 9', '2026-11-30 12:00', '2026-11-30 12:10', 'Glue');
    """)
    con.commit()
    con.close()
    return path


ALLOW = {
    "work_orders": {"entity": "work_orders",
                    "sql": 'SELECT wo_number AS "WO Number", asset AS "Asset", opened AS "Created At", '
                           'closed AS "Completed At", title AS "Title", wo_type AS "Work Type" FROM wo '
                           "ORDER BY wo_number"},
    "downtime": {"entity": "downtime",
                 "sql": 'SELECT line AS "Line", equipment AS "Equipment", start_time AS "Start Time", '
                        'end_time AS "End Time", reason AS "Reason" FROM stops'},
}


def test_sql_source_through_collector_to_dry_run_and_reconciliation(plant_db, tmp_path):
    from collector.sql import (
        AllowList, SqlNotAllowedError, SqlNotSelectError, SqlSource, export_csv, sqlite_readonly,
    )
    from parser.migration import (
        SOURCES, Existing, ExistingMachine, detect_entity, detect_mapping, dry_run, natural_keys, parse_source,
        read_headers, reconcile,
    )

    assert "read_only_sql" in SOURCES["sql_database"].methods
    src = SqlSource(lambda: sqlite_readonly(plant_db), AllowList.from_mapping(ALLOW), dialect="sqlite")
    watched = tmp_path / "collector-watch"

    # 1) the collector exports what the allow list names, and nothing else
    wo_csv = export_csv(src, "work_orders", watched)
    stops_csv = export_csv(src, "downtime", watched)
    with pytest.raises(SqlNotAllowedError):
        src.run_sql("select * from wo")
    with pytest.raises(SqlNotSelectError):
        src.run_sql("update wo set title = 'x'")
    with pytest.raises(sqlite3.OperationalError):
        sqlite_readonly(plant_db).execute("delete from wo")

    # 2) detect + map (the sql_database source offers every tabular entity)
    machines = (ExistingMachine(id="m1", name="Filler PLC cell", external_id="FL1-FILL", source_format="maximo",
                                serial=None, line_id="l1", plant_id="p1"),
                ExistingMachine(id="m2", name="Capper press", external_id="FL1-CAP", source_format="maximo",
                                serial=None, line_id="l1", plant_id="p1"))
    lines = (("l1", "Filler line 1"),)
    wo_data, stops_data = wo_csv.read_bytes(), stops_csv.read_bytes()
    assert detect_entity("sql_database", read_headers(wo_data)) == "work_orders"
    assert detect_entity("sql_database", read_headers(stops_data)) == "downtime"
    wm = detect_mapping("sql_database", "work_orders", read_headers(wo_data))
    assert wm.missing == [] and wm.column_map["external_id"] == "WO Number"

    # 3) dry run: counts, unmatched machine, rejected row; nothing written anywhere
    wo = parse_source("work_orders", wo_data, format=wm.importer_format, column_map=wm.column_map)
    r = dry_run(wo, Existing(machines=machines, lines=lines))
    assert (r.total_rows, r.valid_rows, r.will_create, r.written) == (4, 3, 3, False)
    assert [u["ref"] for u in r.unmatched] == ["Ghost machine"] and [x["row"] for x in r.rejected] == [5]
    dm = detect_mapping("sql_database", "downtime", read_headers(stops_data))
    stops = parse_source("downtime", stops_data, format=dm.importer_format, column_map=dm.column_map)
    rs = dry_run(stops, Existing(machines=machines, lines=lines))
    assert [u["ref"] for u in rs.unmatched] == ["Labeller 9"] and rs.valid_rows == 2

    # 4) parallel run: the CMMS stays the system of record; a later export carries a new order
    ours = set(natural_keys(wo))                                     # what the import stored
    raw = sqlite3.connect(plant_db)
    raw.execute("insert into wo values ('W-5', 'Filler PLC cell', ?, '', 'New jam', 'CM')", (RECENT,))
    raw.commit()
    raw.close()
    later = export_csv(src, "work_orders", watched).read_bytes()
    wo2 = parse_source("work_orders", later, format=wm.importer_format, column_map=wm.column_map)
    rec = reconcile(wo2, ours=ours, ours_count=len(ours), now=datetime.now(timezone.utc))
    assert (rec.source_count, rec.matched, rec.only_in_ours, rec.in_sync) == (4, 3, 0, False)
    assert [m["key"] for m in rec.missing] == ["W-5"] and [m["key"] for m in rec.recent_missing] == ["W-5"]
    after = reconcile(wo2, ours=ours | set(natural_keys(wo2)), ours_count=4, now=datetime.now(timezone.utc))
    assert after.in_sync


# ---- with a database: the full line pilot through the API -----------------------------------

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
    from sqlalchemy import text  # noqa: F401
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.migration_project')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0038_migration_center.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    from sqlalchemy import text

    out = []
    with engine.begin() as conn:
        for name in ("Line pilot plant", "Other company"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def api(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import migration, plants

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(plants.router, migration.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1])
    return c, who


def up(name: str, data: bytes | None = None, **fields):
    return {"files": {"file": (name, data if data is not None else (FX / name).read_bytes(), "text/csv")},
            "data": fields}


def test_line_pilot_cmms_and_mes_through_the_api(api, tenants):
    from v3_harness import principal

    c, who = api
    plant = c.post("/plants", json={"name": f"Akron {uuid.uuid4().hex[:4]}"}).json()["id"]
    line = c.post(f"/plants/{plant}/lines", json={"name": "Filler line 1"}).json()["id"]
    assert {s["key"] for s in c.get("/migration/sources").json()["items"]} >= {"maximo", "ignition", "sql_database"}

    # CMMS: Maximo asset register for the line
    cmms = c.post("/migration/projects", json={"name": "Maximo, line 1 first", "source": "maximo", "scope": "line",
                                               "plant_id": plant, "line_id": line}).json()
    m = c.post(f"/migration/projects/{cmms['id']}/detect", **up("migration_maximo_assets.csv")).json()
    assert (m["entity"], m["importer_format"], m["missing"]) == ("assets", "maximo", [])
    assert c.put("/migration/templates/maximo/assets",
                 json={"column_map": m["column_map"], "project_id": cmms["id"]}).json()["version"] == 1
    d = c.post(f"/migration/projects/{cmms['id']}/dry-run", **up("migration_maximo_assets.csv")).json()["report"]
    assert (d["valid_rows"], d["will_create"], d["written"], len(d["rejected"])) == (4, 4, False, 1)
    assert any(x["by"] == "serial" and x["against"] == "file" for x in d["duplicates"])
    assert c.put(f"/migration/projects/{cmms['id']}/phase", json={"phase": "line_pilot"}).status_code == 200
    imp = c.post(f"/migration/projects/{cmms['id']}/import", **up("migration_maximo_assets.csv")).json()
    assert imp["import_kind"] == "assets" and imp["step"]["counts"]["created"] == 4

    # MES: Ignition downtime CSV for the same line
    mes = c.post("/migration/projects", json={"name": "Ignition, line 1", "source": "ignition", "scope": "line",
                                              "plant_id": plant, "line_id": line}).json()
    d = c.post(f"/migration/projects/{mes['id']}/dry-run", **up("migration_ignition_downtime.csv")).json()["report"]
    assert d["entity"] == "downtime" and "Labeller 9" in [u["ref"] for u in d["unmatched"]]
    assert c.post(f"/migration/projects/{mes['id']}/import",
                  **up("migration_ignition_downtime.csv")).json()["import_kind"] == "kpis"

    # Parallel run: the MES stays the system of record; the next export has one more stop
    c.put(f"/migration/projects/{mes['id']}/phase", json={"phase": "line_pilot"})
    assert c.put(f"/migration/projects/{mes['id']}/phase", json={"phase": "parallel_run"}).status_code == 200
    newer = (FX / "migration_ignition_downtime.csv").read_bytes() + \
        f"Filler line 1,Filler PLC cell,{RECENT},{RECENT_DAY} 08:30,JAM,Bottle jam,Unplanned\n".encode()
    rs = c.post(f"/migration/projects/{mes['id']}/resync", **up("ignition_today.csv", newer)).json()
    assert rs["before"]["matched"] == 3 and len(rs["before"]["missing"]) == 1
    assert len(rs["before"]["recent_missing"]) == 1 and rs["after"]["in_sync"] is True
    again = c.post(f"/migration/projects/{mes['id']}/resync", **up("ignition_today.csv", newer)).json()
    assert again["before"]["in_sync"] and again["after"]["matched"] == 4           # re-sync never duplicates

    prog = c.get(f"/migration/projects/{mes['id']}").json()
    assert prog["project"]["phase"] == "parallel_run" and prog["steps_done"]["resync"] == 2
    assert prog["counts"]["downtime"]["valid_rows"] == 4
    assert ("downtime", "unmatched_machines") in {(i["entity"], i["kind"]) for i in prog["open_issues"]}

    # Optional cut-over: the customer decides; work order execution stays in the CMMS
    co = c.put(f"/migration/projects/{cmms['id']}/cutover",
               json={"move_first": ["troubleshooting", "incidents", "shift_report"],
                     "stays_in_source": ["work_order_execution"], "sign_off": True}).json()
    assert co["cutover"]["stays_in_source"] == ["work_order_execution"] and co["cutover"]["signed_off_at"]

    # Another tenant sees none of it
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    assert c.get(f"/migration/projects/{cmms['id']}").status_code == 404
    assert c.get("/migration/templates").json()["items"] == []
