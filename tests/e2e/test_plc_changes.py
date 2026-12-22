"""E2E (brief 97): "it started after Tuesday", proven or not, from PLC program versions lined up with faults.

plant -> line -> machine -> a person imports the capper's L5X (version 1, with a note) -> faults are quiet ->
the collector folder watcher re-uploads Tuesday's export (version 2, source collector) -> the diff is made on
import: rung 3 logic changed, alarm bit 12 -> 14, jam timer preset 3000 -> 1500, a setpoint, an I/O alias and
module firmware; comment-only and reordered rungs are filtered as noise -> stops pile up after version 2 ->
the machine timeline flags "fault rate rose after version 2" with the counts before/after (rule PLC-CHANGE-FR-1,
no AI) -> the line roll-up shows the same version -> one click attaches the diff to the incident (a timeline
observation) and to an 8D -> the summary without AI cites the changed rungs -> re-importing the same file adds
nothing -> another tenant sees none of it.

Two scenarios:
  * always (CI): the API on in-memory store stand-ins (v3_harness + plc_versions_fake);
  * with STORE_TEST_DATABASE_URL: the same flow on Postgres with RLS (migration 0031).
No network, no LLM, nothing talks to a PLC. The router is mounted locally (api.main is lead-owned).
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "packages" / "parser" / "tests" / "fixtures"
V1 = (FIX / "plc_change_v1.L5X").read_bytes()
V2 = (FIX / "plc_change_v2.L5X").read_bytes()
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global TUESDAY
    TUESDAY = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=6)


def upload(c, mid, data, name, note=None, source="upload"):
    r = c.post(f"/machines/{mid}/plc-versions", params={"source": source},
               files={"file": (name, data, "application/xml")}, data={"note": note} if note else None)
    assert r.status_code == 201, r.text
    return r.json()


def flow(c, mid, line_id, *, backdate, add_downtime, add_incident, add_report, incident_events):
    """The scenario, on whatever store is behind the client. Returns facts for the backend-specific checks."""
    v1 = upload(c, mid, V1, "Capper_Cell_2026-11-24.L5X", note="Baseline after commissioning")
    assert v1["created"] and v1["change"] is None
    v2 = upload(c, mid, V2, "Capper_Cell_2026-12-01.L5X", source="collector")
    assert v2["created"] and v2["previous_version_id"] == v1["version"]["id"]
    assert v2["version"]["source"] == "collector" and v2["change"]["counts"]["rungs_changed"] == 3
    assert not upload(c, mid, V2, "same_again.L5X")["created"]

    # the versions' import times, as they would be: version 1 two weeks before Tuesday, version 2 on Tuesday
    backdate(v1["version"]["id"], TUESDAY - timedelta(days=14))
    backdate(v2["version"]["id"], TUESDAY)

    d = c.get(f"/machines/{mid}/plc-diff").json()
    assert d["from_version"]["id"] == v1["version"]["id"] and d["to_version"]["id"] == v2["version"]["id"]
    rungs = {r["citation"]: r for r in d["rungs"]}
    assert rungs["MainProgram/Faults rung 3"]["after_text"] == \
        "XIC(Capper_Running)GRT(Torque_Raw,Torque_Limit)OTE(Flt_Overtorque);"
    assert rungs["MainProgram/Faults rung 9 (removed)"]["before_text"].startswith("XIC(Flt_Capper_Jam)MOV(")
    tags = {(t["name"], t["field"]): t for t in d["tags"]}
    assert (tags[("Jam_Tmr", "PRE")]["before"], tags[("Jam_Tmr", "PRE")]["after"]) == ("3000", "1500")
    assert tags[("Torque_Limit", "value")]["category"] == "setpoint" and tags[("Cap_Eye", "alias_for")]["category"] == "io"
    assert {(a["operand"], a["change"]) for a in d["alarms"]} == {
        ("Alarm[12]", "removed"), ("Alarm[13]", "added"), ("Alarm[14]", "added")}
    assert d["noise"] == {"comment_only": 2, "reordered": 1, "runtime_values": 2}
    assert "Nothing here connects to or changes the PLC" in d["read_only_note"]

    # faults: one stop in the week before Tuesday, five after
    add_downtime(TUESDAY - timedelta(days=3), "E-104")
    for h in (3, 9, 26, 50, 75):
        add_downtime(TUESDAY + timedelta(hours=h), "E-104" if h != 26 else "E-300")
    add_downtime(TUESDAY - timedelta(days=12), "E-104")      # long before: outside the 7-day window
    incident_id = add_incident("Capper jams since Tuesday", TUESDAY + timedelta(hours=27))

    t = c.get(f"/machines/{mid}/plc-timeline", params={"days": 30}).json()
    v2t = next(v for v in t["versions"] if v["id"] == v2["version"]["id"])
    fr = v2t["fault_rate"]
    assert (fr["status"], fr["before_count"], fr["after_count"]) == ("rose", 1, 5)
    assert fr["new_codes"] == ["E-300"] and fr["rule"] == "PLC-CHANGE-FR-1"
    assert t["flagged"] == [v2["version"]["id"]] and v2t["change_id"] == d["change_id"]
    assert t["incidents"][0]["title"] == "Capper jams since Tuesday"
    assert "not proof of cause" in t["rule"]["text"]

    line = c.get(f"/lines/{line_id}/plc-timeline", params={"days": 30}).json()
    assert line["scope"] == "line" and line["flagged"] == [v2["version"]["id"]]
    assert {v["machine_name"] for v in line["versions"]} == {"Capper 1"}

    a = c.post(f"/plc-changes/{d['change_id']}/attach", json={"incident_id": str(incident_id),
                                                                "note": "jams started after this download"}).json()
    assert a["created"] and a["incident_event_added"] and a["url"] == f"/machines/{mid}/changes?change={d['change_id']}"
    assert any("PLC program change attached as evidence" in e for e in incident_events(incident_id))
    report_id = add_report(incident_id)
    assert c.post(f"/plc-changes/{d['change_id']}/attach", json={"problem_report_id": str(report_id)}).json()["created"]
    assert len(c.get(f"/plc-changes/{d['change_id']}").json()["links"]) == 2

    s = c.post(f"/plc-changes/{d['change_id']}/summary").json()
    assert s["ai_status"] == "not_configured" and s["label"] == "Generated from the diff, no AI"
    assert "MainProgram/Faults rung 3" in s["citations"]
    assert "preset Jam_Tmr.PRE: 3000 -> 1500" in s["highlights"]
    return SimpleNamespace(v1=v1, v2=v2, change_id=d["change_id"])


# ---- always: in-memory stand-ins --------------------------------------------------------------------

def test_plc_change_tracking_on_stand_ins(monkeypatch):
    from api.routes import plc_versions
    from plc_versions_fake import file_store, install_fake_plc_versions
    from v3_harness import FakeSession, TENANT_B, USER_B, install_fake_store, make_client, principal

    import store

    db = install_fake_store(monkeypatch)
    inst = install_fake_plc_versions(monkeypatch, db)
    c, who = make_client(plc_versions.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    writer, reader = file_store(inst.files)
    c.app.dependency_overrides[plc_versions.get_program_writer] = lambda: writer
    c.app.dependency_overrides[plc_versions.get_program_reader] = lambda: reader
    c.app.dependency_overrides[plc_versions.get_summary_llm] = lambda: None
    s = FakeSession(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    line = store.lines.create(s, store.plants.create(s, "Plant 1").id, "Line 4")
    m = store.machines.create(s, line.id, "Capper 1")

    def backdate(vid, at):
        inst.repo.versions = [(t, v if str(v.id) != vid else type(v)(**{**v.__dict__, "imported_at": at}))
                              for t, v in inst.repo.versions]

    out = flow(c, m.id, line.id, backdate=backdate,
               add_downtime=lambda at, code: inst.repo.add_downtime(s, m.id, at, code=code),
               add_incident=lambda title, at: inst.repo.add_incident(s, m.id, title, at).id,
               add_report=lambda incident_id: inst.repo.add_problem_report(s),
               incident_events=lambda iid: [e.text for i, e in inst.incidents.events if i == iid])
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/machines/{m.id}/plc-versions").status_code == 404
    assert c.get(f"/plc-changes/{out.change_id}").status_code == 404


# ---- with Postgres: the same flow under RLS --------------------------------------------------------

def _db_url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def test_plc_change_tracking_on_postgres(monkeypatch):
    from sqlalchemy import text

    from store import incidents, lines, machines, make_engine, plants, tenant_session
    from store import problem_reports as pr

    from api.routes import plc_versions
    from plc_versions_fake import file_store
    from v3_harness import make_client, principal

    engine = make_engine(_db_url())
    with engine.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.plc_version')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0031_plc_versions.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    users = []
    with engine.begin() as conn:
        for name in ("E2E PLC A", "E2E PLC B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            users.append((str(tid), str(uid)))
    me = users[0]
    with tenant_session(engine, *me) as s:
        line = lines.create(s, plants.create(s, "E2E plant").id, "Line 4")
        m = machines.create(s, line.id, "Capper 1")
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(plc_versions.router)
    who.current = principal(tenant=me[0], user=me[1], scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    files: dict[str, bytes] = {}
    writer, reader = file_store(files)
    c.app.dependency_overrides[plc_versions.get_program_writer] = lambda: writer
    c.app.dependency_overrides[plc_versions.get_program_reader] = lambda: reader
    c.app.dependency_overrides[plc_versions.get_summary_llm] = lambda: None

    def sql(stmt, **p):
        with tenant_session(engine, *me) as s:
            return s.conn.execute(text(stmt), p)

    def add_downtime(at, code):
        sql("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
            "reason_code) values (:t, :l, :m, :k, :a, :b, :c)", t=me[0], l=line.id, m=m.id, k=uuid.uuid4().hex,
            a=at, b=at + timedelta(minutes=12), c=code)

    def add_incident(title, at):
        with tenant_session(engine, *me) as s:
            return incidents.create(s, incidents.IncidentIn(title=title, machine_id=m.id, started_at=at)).id

    def add_report(incident_id):
        with tenant_session(engine, *me) as s:
            return pr.create(s, pr.ReportIn(incident_id=incident_id, kind="8d", title="Capper jams")).id

    def incident_events(iid):
        with tenant_session(engine, *me) as s:
            return [e.text for e in incidents.list_events(s, iid)]

    out = flow(c, m.id, line.id,
               backdate=lambda vid, at: sql("update plc_version set imported_at = :a where id = :id", a=at, id=vid),
               add_downtime=add_downtime, add_incident=add_incident, add_report=add_report,
               incident_events=incident_events)
    who.current = principal(tenant=users[1][0], user=users[1][1])
    assert c.get(f"/machines/{m.id}/plc-timeline").status_code == 404
    assert c.get(f"/plc-changes/{out.change_id}").status_code == 404
    engine.dispose()
