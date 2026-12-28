"""Bring any table (brief 145) through the routes on a real Postgres with RLS: preview -> a person confirms ->
import -> next week's export of the same shape imports with no questions -> a changed header asks again ->
another tenant sees none of it. Stops land in the stop history and resolved incidents.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise. Data is synthetic.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "tests" / "fixtures" / "tables"
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "review:write", "ai:use"})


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
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0066_table_mappings.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Table plant", "Other company"):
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

    from api.routes import day_one, table_import

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(table_import.router, day_one.router)
    c.app.dependency_overrides[table_import.get_table_mapping_llm] = lambda: None
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=SCOPES)
    return c, who


@pytest.fixture
def line(engine, tenants):
    from store import lines, machines, plants, tenant_session

    tid, uid = tenants[0]
    tag = uuid.uuid4().hex[:6]
    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, f"Synthetic Bottling {tag}")
        ln = lines.create(s, p.id, "Line 3")
        ms = {n: machines.create(s, ln.id, n) for n in ("Filler 1", "Capper 2", "Labeler 3", "Case Packer 4")}
    return str(ln.id), {n: str(m.id) for n, m in ms.items()}


def _xlsx():
    return {"file": ("downtime_merged_headers.xlsx", (FIX / "downtime_merged_headers.xlsx").read_bytes(),
                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}


def _sql(body: bytes | None = None):
    return {"file": ("sqlserver_stops.csv", body or (FIX / "sqlserver_stops.csv").read_bytes(), "text/csv")}


def test_excel_stop_log_preview_confirm_import(api, line, engine, tenants):
    from store import tenant_session

    c, _ = api
    line_id, ms = line
    r = c.post(f"/lines/{line_id}/table-import/preview", files=_xlsx(), data={"source_name": "Line 3 stop log"})
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["target"], p["saved"]["status"], p["ready"], p["no_questions"]) == ("stops", "none", True, False)
    assert [col["field"] for col in p["columns"]] == ["date", "machine", "start", "end", "duration", "reason",
                                                      "action", "shift", "skip"]
    assert p["preview_rows"][3]["end_rule"] == "next_day" and p["preview_rows"][0]["machine"] == "Filler 1"
    mapping = {col["header"]: "notes" if col["field"] in (None, "skip") else col["field"]
               for col in p["columns"]}      # a person confirms each column
    r = c.post(f"/lines/{line_id}/table-import", files=_xlsx(),
               data={"source_name": "Line 3 stop log", "mapping": json.dumps(mapping)})
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["imported"], d["matched_machines"], d["incidents_created"], d["saved"]) == (5, 5, 5, "new")
    assert {x["code"]: x["rows"] for x in d["summary"]["reasons"]} == {
        "above_header": [1], "duplicate": [8], "blank": [12], "totals": [13], "no_end": [10]}
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        ev = s.conn.execute(text("select e.machine_id, e.reason_code, e.reason_text, e.ended_at - e.started_at as d "
                                 "from downtime_event e where e.line_id = :l order by e.started_at"),
                            {"l": line_id}).all()
        assert [str(e.machine_id) for e in ev] == [ms["Filler 1"], ms["Capper 2"], ms["Labeler 3"],
                                                  ms["Case Packer 4"], ms["Capper 2"]]
        assert "Operator: K. Lee" in ev[1].reason_text
        inc = s.conn.execute(text("select title, status, fix_text from incident where line_id = :l order by started_at"),
                             {"l": line_id}).all()
        assert [(i.title, i.status) for i in inc][:2] == [("E-102 bowl low level", "resolved"),
                                                          ("Cap chute jam", "resolved")]
    # next week's export of the same shape: no questions, no mapping sent, rows updated not duplicated
    r = c.post(f"/lines/{line_id}/table-import/preview", files=_xlsx(), data={"source_name": "LINE 3 STOP LOG"})
    assert r.json()["no_questions"] is True and r.json()["saved"]["status"] == "reused"
    r = c.post(f"/lines/{line_id}/table-import", files=_xlsx(), data={"source_name": "Line 3 stop log"})
    assert r.status_code == 201, r.text
    assert (r.json()["used_saved_mapping"], r.json()["saved"], r.json()["incidents_created"]) == (True, "reused", 0)
    with tenant_session(engine, tid, uid) as s:
        n = s.conn.execute(text("select count(*) from downtime_event where line_id = :l"), {"l": line_id}).scalar_one()
        assert n == 5
    page = c.get(f"/lines/{line_id}/table-mappings").json()
    assert [(m["source_name"], m["use_count"]) for m in page["items"]] == [("Line 3 stop log", 2)]


def test_sql_export_changed_header_asks_again_and_alias_is_reused(api, line):
    c, _ = api
    line_id, ms = line
    p = c.post(f"/lines/{line_id}/table-import/preview", files=_sql(), data={"source_name": "dashboard"}).json()
    assert [m["raw"] for m in p["machines"] if m["status"] in ("review", "none")] == ["CASEPACKER_04"]
    # a person settles CASEPACKER_04 once (brief 118's alias), then confirms the columns
    a = c.post(f"/lines/{line_id}/machine-aliases", json={"raw_name": "CASEPACKER_04",
                                                         "machine_id": ms["Case Packer 4"]})
    assert a.status_code == 201, a.text
    mapping = {col["header"]: col["field"] or "notes" for col in p["columns"]} | {"EnteredBy": "skip"}
    r = c.post(f"/lines/{line_id}/table-import", files=_sql(),
               data={"source_name": "dashboard", "mapping": json.dumps(mapping)})
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["imported"], d["matched_machines"], d["machines_to_review"]) == (5, 5, [])
    assert d["summary"]["skipped_columns"] == ["EnteredBy"]          # a person's choice, listed, not silent
    changed = (FIX / "sqlserver_stops.csv").read_bytes().replace(b"StopReason", b"Reason")
    r = c.post(f"/lines/{line_id}/table-import", files=_sql(changed), data={"source_name": "dashboard"})
    assert r.status_code == 409
    p2 = c.post(f"/lines/{line_id}/table-import/preview", files=_sql(changed), data={"source_name": "dashboard"}).json()
    assert p2["saved"]["status"] == "changed" and p2["saved"]["added_headers"] == ["Reason"]


def test_pasted_query_result_and_production_counts(api, line):
    c, _ = api
    line_id, _ = line
    pasted = (FIX / "sqlserver_stops_results.txt").read_text(encoding="utf-8")
    p = c.post(f"/lines/{line_id}/table-import/preview", data={"text": pasted, "source_name": "SSMS paste"}).json()
    assert p["file"]["layout"] == "fixed width" and p["summary"]["imported"] == 3
    mes = {"file": ("mes.csv", (FIX / "mes_shift_report_totals.csv").read_bytes(), "text/csv")}
    p = c.post(f"/lines/{line_id}/table-import/preview", files=mes, data={"source_name": "MES"}).json()
    mapping = json.dumps({col["header"]: col["field"] for col in p["columns"]})
    r = c.post(f"/lines/{line_id}/table-import", files=mes, data={"source_name": "MES", "mapping": mapping})
    assert r.status_code == 422 and "ideal cycle" in r.text
    r = c.post(f"/lines/{line_id}/table-import", files=mes,
               data={"source_name": "MES", "mapping": mapping, "ideal_cycle_seconds": "0.6"})
    assert r.status_code == 201, r.text
    assert (r.json()["target"], r.json()["imported"], r.json()["summary"]["skipped"]) == ("production", 6, 7)
    r = c.post(f"/lines/{line_id}/table-import", files=mes, data={"source_name": "MES"})
    assert r.status_code == 201 and r.json()["used_saved_mapping"]   # the ideal cycle time was saved too


def test_bad_mapping_and_other_tenant(api, line, tenants):
    from v3_harness import principal

    c, who = api
    line_id, _ = line
    r = c.post(f"/lines/{line_id}/table-import", files=_sql(),
               data={"source_name": "x", "mapping": json.dumps({"StartTime": "start"})})
    assert r.status_code == 422 and "not confirmed" in r.text
    ok = c.post(f"/lines/{line_id}/table-import/preview", files=_sql(), data={"source_name": "secret"})
    mapping = json.dumps({col["header"]: col["field"] or "notes" for col in ok.json()["columns"]})
    made = c.post(f"/lines/{line_id}/table-import", files=_sql(), data={"source_name": "secret", "mapping": mapping})
    mid = made.json()["mapping_id"]
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=SCOPES)
    assert c.post(f"/lines/{line_id}/table-import/preview", files=_sql()).status_code == 404
    assert c.get(f"/lines/{line_id}/table-mappings").status_code == 404
    assert c.delete(f"/table-mappings/{mid}").status_code == 404
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=SCOPES)
    assert c.delete(f"/table-mappings/{mid}").status_code == 204
