"""Input checks (brief 153) through the routes on a real Postgres with RLS: a form's stop checked before saving ->
a stop table imported with brief 145's route -> its flagged rows with rules and numbers -> keep / fix / exclude ->
the excluded stops for the impact number -> another tenant sees none of it.

The router is not registered in api.main yet (lead-owned): these tests mount it on a local app.
Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; validation tests run without one. Synthetic data.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write"})
UTC = timezone.utc
T0 = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)
MAPPING = {"Machine": "machine", "Start": "start", "End": "end", "Reason": "reason"}


# ---- no database: validation -------------------------------------------------------------------------

def _plain_client(scopes=SCOPES):
    from v3_harness import make_client, principal

    from api.routes import input_checks

    c, who = make_client(input_checks.router)
    who.current = principal(scopes=scopes)
    return c


@pytest.mark.parametrize("body", [
    {"stops": [{"start": "2026-11-02T06:00:00Z"}] * 501},
    {"readings": [{"parameter_id": str(uuid.uuid4()), "ts": "2026-11-02T06:00:00Z", "value": "NaN"}]},
    {"counts": [{"start": "2026-11-02T06:00:00Z", "end": "2026-11-02T07:00:00Z", "good": -1}]},
])
def test_before_save_validation(body):
    c = _plain_client()
    assert c.post(f"/lines/{uuid.uuid4()}/input-checks", json=body).status_code == 422


@pytest.mark.parametrize("body", [
    {"record_kind": "stop", "record_id": "x", "decision": "fix"},                 # a fix needs its value
    {"record_kind": "stop", "record_id": "x", "decision": "keep", "value": 3},
    {"record_kind": "stop", "record_id": "x", "decision": "maybe"},
    {"record_kind": "spare", "record_id": "x", "decision": "keep"},
    {"record_kind": "stop", "record_id": "x", "decision": "keep", "rules": ["made_up"]},
])
def test_decision_validation(body):
    assert _plain_client().post("/input-checks/decisions", json=body).status_code == 422


# ---- database ---------------------------------------------------------------------------------------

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
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0069_input_checks.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Checks plant", "Other company"):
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

    from api.routes import input_checks, table_import

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(input_checks.router, table_import.router)
    c.app.dependency_overrides[table_import.get_table_mapping_llm] = lambda: None
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=SCOPES)
    return c, who


@pytest.fixture
def line(engine, tenants):
    """Line 3 with 30 ordinary stops of history (10 to 210 min) and a Line 2 with its own labeler."""
    from parser.mes import DowntimeEvent
    from store import lines, machines, plants, tenant_session
    from store import table_mappings as tmap

    tid, uid = tenants[0]
    tag = uuid.uuid4().hex[:6]
    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, f"Synthetic Bottling {tag}")
        ln = lines.create(s, p.id, "Line 3")
        l2 = lines.create(s, p.id, "Line 2")
        ms = {n: machines.create(s, ln.id, n) for n in ("Filler 1", "Capper 2")}
        machines.create(s, l2.id, "Labeler 9")
        evs = []
        for i, m in enumerate([10, 20, 30, 45, 60, 90, 120, 150, 180, 210] * 3):
            t = T0 - timedelta(days=40) + timedelta(hours=6 * i)
            evs.append(DowntimeEvent(t, t + timedelta(minutes=m), "Filler 1" if i % 2 else "Capper 2", None,
                                     "E-1", "Jam", False, i + 2))
        tmap.save_stops(s, ln.id, filename="history.csv", file_type="csv", column_map={"a": "start"}, events=evs,
                        skipped=[], data_rows=len(evs), machine_ids={n: str(m.id) for n, m in ms.items()})
    return str(ln.id), {n: str(m.id) for n, m in ms.items()}, str(l2.id)


def _csv():
    rows = ["Machine,Start,End,Reason",
            "Filler 1,2026-11-02 06:00,2026-11-02 21:00,Bowl low level",      # 900 min typed for 90
            "Capper 2,2026-11-02 08:00,2026-11-02 08:30,Cap chute jam",
            "Capper 2,2026-11-02 08:20,2026-11-02 08:40,Cap chute jam again",  # overlaps the row above
            "Labeler 9,2026-11-02 10:00,2026-11-02 10:15,Glue",                # a machine of Line 2
            "Filler 1,2026-11-03 06:00,2026-11-03 06:25,Jam"]
    return {"file": ("line3_stops.csv", ("\n".join(rows) + "\n").encode(), "text/csv")}


def test_before_save_flags_900_minutes_and_blocks_nothing(api, line):
    c, _ = api
    line_id, ms, _ = line
    body = {"stops": [{"ref": "form", "machine_id": ms["Filler 1"], "start": "2026-11-05T06:00:00Z",
                       "minutes": 900}]}
    r = c.post(f"/lines/{line_id}/input-checks", json=body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["blocking"] is False and d["checked"] == 1
    [f] = d["flags"]
    assert f["rule"] == "stop_too_long" and f["ref"] == "form"
    assert f["before_save"] == ("This looks unusual: 900 min is longer than any stop on this line (max 210). It is "
                                "also more than 8 hours (480 min). Save anyway or fix it.")
    ok = c.post(f"/lines/{line_id}/input-checks", json={"stops": [{"machine_id": ms["Filler 1"],
                                                                     "start": "2026-11-05T06:00:00Z",
                                                                     "minutes": 90}]})
    assert ok.json()["flags"] == []


def test_before_save_count_and_machine_of_another_line(api, line, engine, tenants):
    from store import tenant_session

    c, _ = api
    line_id, ms, l2 = line
    with tenant_session(engine, *tenants[0]) as s:
        lab = s.conn.execute(text("select id from machine where line_id = :l"), {"l": l2}).scalar_one()
        s.conn.execute(text("insert into production_run (tenant_id, line_id, machine_id, natural_key, started_at, "
                            "ended_at, good_count, ideal_cycle_seconds) values (:t, :l, :m, :k, :a, :b, 3000, 1.0)"),
                       {"t": tenants[0][0], "l": line_id, "m": ms["Filler 1"], "k": f"k{uuid.uuid4()}",
                        "a": T0 - timedelta(days=3), "b": T0 - timedelta(days=3) + timedelta(hours=1)})
    r = c.post(f"/lines/{line_id}/input-checks", json={
        "stops": [{"machine_id": str(lab), "start": "2026-11-05T06:00:00Z", "minutes": 20}],
        "counts": [{"machine_id": ms["Filler 1"], "start": "2026-11-05T06:00:00Z", "end": "2026-11-05T07:00:00Z",
                    "good": 4400, "scrap": 100}]})
    assert r.status_code == 200, r.text
    rules = {f["rule"]: f for f in r.json()["flags"]}
    assert rules["stop_other_line"]["message"] == "Labeler 9 is a machine of Line 2, not Line 3."
    assert rules["count_above_rated"]["numbers"]["max_parts"] == 3600


def test_before_save_reading_against_its_last_90_days(api, line, engine, tenants):
    from store import tenant_session

    c, _ = api
    line_id, ms, _ = line
    pid = uuid.uuid4()
    with tenant_session(engine, *tenants[0]) as s:
        s.conn.execute(text("insert into process_parameter (id, tenant_id, machine_id, name, unit) values "
                            "(:p, :t, :m, 'Bowl temp', 'degC')"), {"p": pid, "t": tenants[0][0], "m": ms["Filler 1"]})
        for i, v in enumerate([80.0, 81.0, 79.0, 80.5, 79.5] * 6):
            s.conn.execute(text("insert into process_sample (tenant_id, parameter_id, ts, value) values "
                                "(:t, :p, :ts, :v)"), {"t": tenants[0][0], "p": pid,
                                                       "ts": T0 - timedelta(hours=i + 1), "v": v})
    r = c.post(f"/lines/{line_id}/input-checks", json={"readings": [
        {"ref": "r", "parameter_id": str(pid), "ts": T0.isoformat(), "value": 8.0}]})
    assert r.status_code == 200, r.text
    [f] = r.json()["flags"]
    assert f["rule"] == "reading_outlier" and "Bowl temp's last 90 days" in f["message"]
    assert str(pid) not in f["message"]


def test_import_flags_then_keep_fix_exclude(api, line, engine, tenants):
    from store import tenant_session

    c, _ = api
    line_id, ms, _ = line
    r = c.post(f"/lines/{line_id}/table-import", files=_csv(),
               data={"source_name": "Line 3 stops", "mapping": json.dumps(MAPPING), "target": "stops"})
    assert r.status_code == 201, r.text
    imp = r.json()["import_id"]
    page = c.get(f"/lines/{line_id}/input-checks/imports").json()
    assert page["items"][0]["import_id"] == imp and page["items"][0]["kind"] == "mes"
    r = c.get(f"/lines/{line_id}/input-checks/imports/mes/{imp}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["checked"], d["flagged"], d["filename"]) == (5, 4, "Line 3 stops")
    by_row = {x["source_row"]: x for x in d["rows"]}
    assert sorted(by_row) == [2, 3, 4, 5]
    assert [f["rule"] for f in by_row[2]["flags"]] == ["stop_too_long"]
    assert by_row[2]["flags"][0]["numbers"]["history_max"] == 210 and by_row[2]["value"] == 900
    assert [f["rule"] for f in by_row[3]["flags"]] == ["stop_overlap"]
    assert [f["rule"] for f in by_row[5]["flags"]] == ["stop_other_line"]
    assert d["decisions"] == {"undecided": 4, "keep": 0, "fix": 0, "exclude": 0}

    fix = c.post("/input-checks/decisions", json={
        "record_kind": "stop", "record_id": by_row[2]["record_id"], "decision": "fix", "value": 90,
        "rules": ["stop_too_long"], "import_kind": "mes", "import_id": imp, "note": "typed 900 for 90"})
    assert fix.status_code == 200, fix.text
    assert (fix.json()["old_value"], fix.json()["new_value"]) == (900, 90)
    c.post("/input-checks/decisions", json={"record_kind": "stop", "record_id": by_row[3]["record_id"],
                                            "decision": "keep", "rules": ["stop_overlap"]})
    c.post("/input-checks/decisions", json={"record_kind": "stop", "record_id": by_row[5]["record_id"],
                                            "decision": "exclude", "rules": ["stop_other_line"]})
    d = c.get(f"/lines/{line_id}/input-checks/imports/mes/{imp}").json()
    assert d["flagged"] == 3 and d["decisions"] == {"undecided": 1, "keep": 1, "fix": 0, "exclude": 1}
    ex = c.get(f"/lines/{line_id}/input-checks/excluded").json()
    assert ex["stops"] == 1 and ex["stop_ids"] == [by_row[5]["record_id"]]
    with tenant_session(engine, *tenants[0]) as s:
        dur = s.conn.execute(text("select ended_at - started_at from downtime_event where id = :i"),
                             {"i": by_row[2]["record_id"]}).scalar_one()
    assert dur == timedelta(minutes=90)


def test_other_tenant_sees_nothing(api, line, tenants):
    from v3_harness import principal

    c, who = api
    line_id, _, _ = line
    r = c.post(f"/lines/{line_id}/table-import", files=_csv(),
               data={"source_name": "Line 3 stops", "mapping": json.dumps(MAPPING), "target": "stops"})
    imp = r.json()["import_id"]
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=SCOPES)
    assert c.get(f"/lines/{line_id}/input-checks/imports/mes/{imp}").status_code == 404
    assert c.get(f"/lines/{line_id}/input-checks/imports").status_code == 404
    assert c.get(f"/lines/{line_id}/input-checks/excluded").status_code == 404
    assert c.post(f"/lines/{line_id}/input-checks", json={"stops": []}).status_code == 404


def test_web_sample_matches_the_rules():
    """apps/web/features/input-checks/sample-import.json is the API's answer for this module's synthetic data (the
    `line` history plus `_csv()`). Recompute its flags with the rules, no database, so the offline screen never
    drifts from them."""
    from rules import input_checks as ic

    sample = json.loads((REPO / "apps" / "web" / "features" / "input-checks" / "sample-import.json")
                        .read_text(encoding="utf-8"))
    hist = []
    for i, m in enumerate([10, 20, 30, 45, 60, 90, 120, 150, 180, 210] * 3):
        t = T0 - timedelta(days=40) + timedelta(hours=6 * i)
        hist.append(ic.HistoryStop(ref=f"h{i}", machine="Filler 1" if i % 2 else "Capper 2", start=t,
                                   end=t + timedelta(minutes=m)))
    stops = []
    for k, line_ in enumerate(_csv()["file"][1].decode().splitlines()[1:]):
        name, a, b, _ = line_.split(",")
        s, e = (datetime.fromisoformat(x).replace(tzinfo=UTC) for x in (a, b))
        other = name == "Labeler 9"
        stops.append(ic.StopIn(ref=f"row{k + 2}", start=s, end=e, machine=None if other else name,
                               machine_name=name if other else None, machine_line_id="L2" if other else None,
                               machine_line="Line 2" if other else None, label=f"row {k + 2}"))
    stored = [ic.HistoryStop(ref=x.ref, machine=x.machine, start=x.start, end=x.end, label=x.label)  # type: ignore[arg-type]
              for x in stops]
    rep = ic.check_stops(stops, line_id="L3", line="Line 3", history=[*hist, *stored])
    got = {(int(f.ref[3:]), f.rule): ic.before_save_text(f) for f in rep.flags}
    want = {(r["source_row"], f["rule"]): f["before_save"] for r in sample["rows"] for f in r["flags"]}
    assert got == want and sample["flagged"] == len(rep.flagged_refs) == 4
