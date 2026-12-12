"""E2E (brief 145): bring any table. A plant with no CMMS stop log gives us what it has: an Excel downtime sheet
with merged headers, a SQL Server query result (saved as CSV or pasted as text), an MES shift report with totals
rows, a Spanish stop log. Nothing cleaned by hand; we never connect to their database.

Two scenarios:
  * always (CI): each synthetic file goes through the real safe readers (parser.tables), the fixed mapping rules
    (rules.table_mapping), the AI proposer on FakeLLM for the columns the rules left over, and the preview builder
    of the API -> the first 20 rows exactly as they will be stored, and every skipped row counted with its reason.
  * with STORE_TEST_DATABASE_URL: through the API on Postgres with RLS (migration 0066): preview -> a person
    confirms each column -> import -> the stops are in the line's stop history (what KPIs and the pilot read) and,
    with what fixed them, in "seen before" -> next week's export of the same shape imports with no questions ->
    a changed header asks again -> another tenant sees none of it.
Synthetic files only. No network, no real LLM; nothing is written to a PLC, MES, CMMS or the plant's database.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "tables"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

LINE3 = [("m1", "Filler 1"), ("m2", "Capper 2"), ("m3", "Labeler 3"), ("m4", "Case Packer 4")]
LINEA3 = [("m1", "Llenadora 1"), ("m2", "Taponadora 2"), ("m3", "Etiquetadora 3"), ("m4", "Encajonadora 4")]
UTC = timezone.utc


def _preview(name, *, text=False, machines=LINE3, locale="en-US", llm=None, **kw):
    from parser.tables import read_pasted, read_tables

    from api.routes.table_import import build_preview

    f = read_pasted((FIX / name).read_text(encoding="utf-8")) if text else read_tables((FIX / name).read_bytes(), name)
    base = dict(sheet=None, line_id=uuid.uuid4(), line="Line 3", machines=machines, aliases={}, source_name=name,
                target=None, locale=locale, saved=None, person=None, llm=llm, use_ai=llm is not None,
                ideal_cycle_seconds=None, duration_units={})
    return build_preview(f=f, **{**base, **kw})[0]


# ---- always: the four files -> rows as stored, nothing hidden -------------------------------------------

def test_excel_downtime_sheet_with_merged_headers():
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse

    llm = FakeLLM([LLMResponse(text=json.dumps({"columns": [
        {"header": "Operator", "field": "notes", "reason": "names of people, kept with the stop"}]}))])
    p = _preview("downtime_merged_headers.xlsx", llm=llm)
    assert p.file.sheets[0].merged_header and p.target == "stops" and p.ready
    op = next(c for c in p.columns if c.header == "Operator")
    assert (op.field, op.origin) == ("skip", "header") and op.warnings      # names: flagged and left out (brief 171)
    assert [r["source_row"] for r in p.preview_rows] == [5, 6, 7, 9, 11]
    assert p.preview_rows[3]["ended_at"] == "2026-11-05T00:25:00Z"           # crossed midnight
    assert {r.code: r.rows for r in p.summary.reasons} == {
        "above_header": [1], "duplicate": [8], "blank": [12], "totals": [13], "no_end": [10]}


def test_sql_server_export_saved_and_pasted():
    saved = _preview("sqlserver_stops.csv")
    pasted = _preview("sqlserver_stops_results.txt", text=True)
    assert saved.summary.imported == 5 and pasted.summary.imported == 3
    assert saved.preview_rows[0]["minutes"] == 30                            # 1800 seconds
    assert {r.code for r in pasted.summary.reasons} == {"separator", "blank", "note", "no_end"}


def test_mes_report_with_totals_rows():
    p = _preview("mes_shift_report_totals.csv", ideal_cycle_seconds=0.6)
    assert p.target == "production" and p.ready
    assert sum(r["good"] for r in p.preview_rows) == 246560                 # the report's own Total, not doubled
    assert {r.code: r.rows for r in p.summary.reasons}["totals"] == [7, 12, 13]


def test_spanish_stop_log():
    p = _preview("paradas_linea3_es.csv", machines=LINEA3, locale="es-MX")
    assert p.date_order == "day_first" and all(c.field for c in p.columns)
    assert p.preview_rows[0]["started_at"] == "2026-11-02T06:10:00Z"
    assert [m.status for m in p.machines] == ["auto"] * 4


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
        if raw.execute("select to_regclass('public.table_mapping')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0066_table_mappings.sql"]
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
        for name in ("No-CMMS bottling plant", "Other company"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "review:write"})


def test_any_table_through_the_api_feeds_the_stop_history(engine, tenants, monkeypatch):
    from store import incidents, kpis, lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import table_import

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(table_import.router)
    c.app.dependency_overrides[table_import.get_table_mapping_llm] = lambda: None   # no provider: a person decides
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=SCOPES)
    with tenant_session(engine, *tenants[0]) as s:
        p = plants.create(s, f"Synthetic Bottling {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Line 3")
        for _, n in LINE3:
            machines.create(s, ln.id, n)
    files = {"file": ("downtime_merged_headers.xlsx", (FIX / "downtime_merged_headers.xlsx").read_bytes(),
                      "application/octet-stream")}
    form = {"source_name": "Line 3 downtime log"}

    pv = c.post(f"/lines/{ln.id}/table-import/preview", files=files, data=form)
    assert pv.status_code == 200, pv.text
    # Every column is placed by rules now (the Operator column holds people's names, so it is skipped by
    # default, brief 171), so the AI is not asked at all.
    assert pv.json()["ai"]["status"] == "not_asked"
    assert any(col["header"] == "Operator" and col["field"] == "skip" for col in pv.json()["columns"]), pv.json()["columns"]
    confirmed = {col["header"]: col["field"] or "notes" for col in pv.json()["columns"]}
    r = c.post(f"/lines/{ln.id}/table-import", files=files, data=form | {"mapping": json.dumps(confirmed)})
    assert r.status_code == 201, r.text
    assert (r.json()["imported"], r.json()["summary"]["skipped"]) == (5, 5)

    with tenant_session(engine, *tenants[0]) as s:
        evs = kpis.events_for_line(s, ln.id, datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 8, tzinfo=UTC))
        assert len(evs) == 5 and all(e.machine_id for e in evs)
        assert sum((e.ended_at - e.started_at).total_seconds() / 60 for e in evs) == 30 + 90 + 90 + 45 + 20
        seen = incidents.search_resolved(s, "chute jam")
        assert seen and seen[0].incident.fix_text.startswith("Cleared chute")    # what fixed it last time

    again = c.post(f"/lines/{ln.id}/table-import", files=files, data=form)       # next week: no questions
    assert again.status_code == 201 and again.json()["used_saved_mapping"]
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=SCOPES)
    assert c.get(f"/lines/{ln.id}/table-mappings").status_code == 404


# ---- brief 171: the stop logs plants really have, each through readers -> rules -> preview ---------------------------

STOPLOGS = ROOT / "tests" / "fixtures" / "stoplogs"


@pytest.mark.parametrize("name,imported,skipped", [
    ("duration_seconds_no_end.csv", 3, 0), ("duration_hhmmss_no_end.csv", 3, 0),
    ("duration_decimal_minutes_no_end.csv", 3, 0), ("duration_decimal_hours_no_end.csv", 3, 0),
    ("excel_serial_dates.csv", 2, 0), ("split_date_time_dayfirst_12h.csv", 3, 0),
    ("state_changes.csv", 2, 5), ("reason_code_and_text_machine_code_and_name.csv", 2, 0),
    ("shift_and_person_columns.csv", 3, 0), ("left_out_rows.csv", 2, 4),
])
def test_real_stop_log_shapes_import_with_a_clear_preview(name, imported, skipped):
    from api.routes.table_import import build_preview
    from parser.tables import read_pasted

    f = read_pasted((STOPLOGS / name).read_text(encoding="utf-8"))
    p = build_preview(f=f, sheet=None, line_id=uuid.uuid4(), line="Line 3", machines=[(uuid.uuid4(), "Filler 1"), (uuid.uuid4(), "Capper")], aliases={},
                      source_name=name, target=None, locale="en-GB", saved=None, person=None, llm=None, use_ai=False,
                      ideal_cycle_seconds=None, duration_units={})[0]
    assert p.target == "stops" and p.ready and not p.missing
    assert (p.summary.imported, p.summary.skipped) == (imported, skipped)
    listed = sum(len(r.rows) for r in p.summary.reasons)
    assert listed == skipped                                  # every row left out is listed, with its reason
    if name.startswith("shift_and_person"):
        op = next(c for c in p.columns if c.header == "Operator")
        assert "Remove personal data" in op.warnings[0] and "John" not in json.dumps([c.samples for c in p.columns])
