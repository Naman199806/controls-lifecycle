"""E2E (brief 153): input checks catch a wrong entry before it bends the numbers.

A plant's stop table has one 900-minute stop typed instead of 90. Two scenarios:
  * always (CI): the synthetic file goes through the real safe reader (parser.tables), the fixed mapping rules
    (rules.table_mapping) and the input-check rules (rules.input_checks) -> the typo is flagged with its rule and
    numbers; a person excludes it -> the impact rule (rules.impact, brief 140) leaves it out and says so in its
    checks.
  * with STORE_TEST_DATABASE_URL: through the API on Postgres with RLS (migration 0069): a form's stop checked
    before saving -> the table imported with brief 145's route -> the import's flagged rows -> a person fixes one
    and excludes one -> the stored stop is corrected, the excluded one feeds the impact checks -> another tenant
    sees none of it.
Synthetic files only. No network, no LLM; nothing is written to a PLC, MES, CMMS or the plant's database.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "input_checks" / "line3_stops_with_typo.csv"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
MAPPING = {"Machine": "machine", "Start": "start", "End": "end", "Reason": "reason"}


def _baseline_pilot():
    from rules import impact

    return impact.ImpactWindow(date(2026, 10, 1), date(2026, 10, 30)), \
        impact.ImpactWindow(date(2026, 10, 31), date(2026, 11, 29))


# ---- always: file -> rules -> flag -> exclude -> impact checks ---------------------------------------------

def test_typo_flagged_then_excluded_from_the_impact_number():
    from parser.tables import read_tables
    from rules import impact
    from rules import input_checks as ic
    from rules import table_mapping as tm

    t = read_tables(FIX.read_bytes(), FIX.name).sheet(None)
    idx = tm.check_mapping(t.headers, MAPPING, "stops")
    conv = tm.convert(t, "stops", idx, locale="en-US", line_name="Line 3", source_name=FIX.name)
    events = [r.as_downtime_event("Line 3") for r in conv.stops]
    assert len(events) == 31
    hist = [ic.HistoryStop(ref=f"row{e.source_row}", machine=e.machine_ref, start=e.start, end=e.end,
                           label=f"row {e.source_row}") for e in events]
    stops = [ic.StopIn(ref=h.ref, start=h.start, end=h.end, machine=h.machine, label=h.label) for h in hist]
    rep = ic.check_stops(stops, line_id="line-3", line="Line 3", history=hist)
    assert rep.flagged_refs == ["row32"]
    [f] = rep.flags
    assert f.rule == "stop_too_long" and f.numbers["history_max"] == 210 and f.numbers["history_stops"] == 30
    assert ic.before_save_text(f).startswith("This looks unusual: 900 min is longer than any stop on this line "
                                             "(max 210).")

    # a person excludes the flagged row: the impact rule never sees it, and its checks say so
    base, pilot = _baseline_pilot()
    excluded = {"row32"}
    kept = [impact.ImpactStop(start=e.start, end=e.end, machine=e.machine_ref, fault_code=e.reason_code,
                              ref=f"row{e.source_row}") for e in events if f"row{e.source_row}" not in excluded]
    res = ic.with_exclusions(impact.compute(baseline=base, pilot=pilot, stops=kept),
                             excluded_starts=[e.start for e in events if f"row{e.source_row}" in excluded])
    assert res.baseline.stops == 30 and res.pilot.stops == 0
    chk = {c.key: c for c in res.checks}["input_checks"]
    assert chk.message.startswith("0 stop(s) in the baseline and 1 in the pilot were excluded by a person")


# ---- with a database: through the API ------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.input_check_decision')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0069_input_checks.sql"]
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
        for name in ("E2E checks plant", "E2E other company"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


def test_input_checks_through_the_api(engine, tenants, monkeypatch):
    from sqlalchemy import text
    from v3_harness import make_client, principal

    from api.routes import input_checks, table_import
    from rules import impact
    from rules import input_checks as ic
    from store import kpis as kpi_store
    from store import input_checks as ic_store
    from store import lines, machines, plants, tenant_session

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(input_checks.router, table_import.router)
    c.app.dependency_overrides[table_import.get_table_mapping_llm] = lambda: None
    tid, uid = tenants[0]
    who.current = principal(tenant=tid, user=uid, scopes=frozenset({"plant:read", "plant:write", "ingest:write"}))
    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, "Synthetic Bottling E2E")
        ln = lines.create(s, p.id, "Line 3")
        filler = machines.create(s, ln.id, "Filler 1")
        machines.create(s, ln.id, "Capper 2")
    line_id = str(ln.id)

    # 1. import the stop table (brief 145's route), then its flagged rows
    r = c.post(f"/lines/{line_id}/table-import", files={"file": (FIX.name, FIX.read_bytes(), "text/csv")},
               data={"source_name": "Line 3 stops", "mapping": json.dumps(MAPPING), "target": "stops"})
    assert r.status_code == 201, r.text
    imp = r.json()["import_id"]
    items = c.get(f"/lines/{line_id}/input-checks/imports").json()["items"]
    assert [(i["import_id"], i["rows"]) for i in items] == [(imp, 31)]
    d = c.get(f"/lines/{line_id}/input-checks/imports/mes/{imp}").json()
    assert (d["checked"], d["flagged"]) == (31, 1)
    [row] = d["rows"]
    assert row["source_row"] == 32 and row["flags"][0]["rule"] == "stop_too_long" and row["value"] == 900

    # 2. the person fixes it to 90; a second look excludes it instead (the file's value comes back)
    fx = c.post("/input-checks/decisions", json={"record_kind": "stop", "record_id": row["record_id"],
                                                 "decision": "fix", "value": 90, "rules": ["stop_too_long"],
                                                 "import_kind": "mes", "import_id": imp})
    assert fx.status_code == 200 and fx.json()["old_value"] == 900
    with tenant_session(engine, tid, uid) as s:
        dur = s.conn.execute(text("select ended_at - started_at from downtime_event where id = :i"),
                             {"i": row["record_id"]}).scalar_one()
    assert dur == timedelta(minutes=90)
    ex = c.post("/input-checks/decisions", json={"record_kind": "stop", "record_id": row["record_id"],
                                                 "decision": "exclude", "rules": ["stop_too_long"]})
    assert ex.status_code == 200 and ex.json()["decision"] == "exclude"
    assert c.get(f"/lines/{line_id}/input-checks/excluded").json()["stops"] == 1

    # 3. a form about to save the same mistake is warned, not blocked (the excluded row is not history)
    w = c.post(f"/lines/{line_id}/input-checks", json={"stops": [
        {"machine_id": str(filler.id), "start": "2026-11-10T06:00:00Z", "minutes": 900}]}).json()
    assert w["blocking"] is False and w["flags"][0]["before_save"].startswith(
        "This looks unusual: 900 min is longer than any stop on this line")

    # 4. the impact number: stored stops minus the excluded ones, and the check that counts them
    base, pilot = _baseline_pilot()
    with tenant_session(engine, tid, uid) as s:
        gone = dict(ic_store.excluded_stop_starts(s, ln.id))
        events = kpi_store.events_for_line(s, ln.id, *ic_store.history_window(
            ic_store.excluded_stop_starts(s, ln.id)[0][1], 60))
    stops = [impact.ImpactStop(start=e.started_at, end=e.ended_at, machine=str(e.machine_id),
                               fault_code=e.reason_code) for e in events if e.id not in gone]
    res = ic.with_exclusions(impact.compute(baseline=base, pilot=pilot, stops=stops), excluded_starts=gone.values())
    assert res.pilot.stops == 0 and res.baseline.stops == 30
    assert {c_.key: c_.ok for c_ in res.checks}["input_checks"] is False

    # 5. another tenant sees none of it
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1],
                            scopes=frozenset({"plant:read", "plant:write"}))
    assert c.get(f"/lines/{line_id}/input-checks/imports/mes/{imp}").status_code == 404
    assert c.post("/input-checks/decisions", json={"record_kind": "stop", "record_id": row["record_id"],
                                                   "decision": "keep"}).status_code == 404
