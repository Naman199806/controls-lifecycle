"""PLC change tracking routes (brief 97): versions, diff, timeline + fault-rate rule, evidence, AI summary.

In-memory stand-ins (v3_harness + plc_versions_fake); the router is mounted on a local app (api.main is
lead-owned: integration note). No network, no LLM (FakeLLM). A Postgres-backed run is at the bottom.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import plc_versions
from api.routes.plc_versions import fault_rate
from plc_versions_fake import file_store, install_fake_plc_versions
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "packages" / "parser" / "tests" / "fixtures"
V1 = (FIX / "plc_change_v1.L5X").read_bytes()
V2 = (FIX / "plc_change_v2.L5X").read_bytes()


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


def ev(start, minutes=10, code="E-104"):
    return SimpleNamespace(started_at=start, ended_at=start + timedelta(minutes=minutes), reason_code=code)


# ---- rule PLC-CHANGE-FR-1 -------------------------------------------------------------------------

def test_fault_rate_rose_fell_and_too_soon():
    at = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
    later = at + timedelta(days=30)
    before = [ev(at - timedelta(days=3))]
    after = [ev(at + timedelta(hours=h), code="E-300" if h == 5 else "E-104") for h in (1, 5, 30, 50)]
    r = fault_rate(at, before + after, now=later)
    assert (r.status, r.before_count, r.after_count, r.window_hours) == ("rose", 1, 4, 168.0)
    assert r.new_codes == ["E-300"] and r.after_minutes == 40.0 and r.rule == "PLC-CHANGE-FR-1"
    r = fault_rate(at, after, now=later, previous_at=at - timedelta(days=30))
    assert r.status == "rose" and r.before_count == 0
    # the window is cut at the next version: events after it do not count
    r = fault_rate(at, before + after, next_at=at + timedelta(hours=26), now=later)
    assert r.window_hours == 26.0 and r.after_count == 2 and r.status == "no_change"
    # fell
    r = fault_rate(at, [ev(at - timedelta(hours=h)) for h in (1, 2, 3, 4)] + [ev(at + timedelta(hours=1))], now=later)
    assert r.status == "fell" and (r.before_count, r.after_count) == (4, 1)
    # 2 after vs 0 before is not enough events to call it
    assert fault_rate(at, after[:2], now=later).status == "no_change"
    assert fault_rate(at, after, now=at + timedelta(hours=6)).status == "too_soon"


# ---- routes on stand-ins ----------------------------------------------------------------------------

@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    inst = install_fake_plc_versions(monkeypatch, db)
    client, who = make_client(plc_versions.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    writer, reader = file_store(inst.files)
    state = {"llm": None}
    client.app.dependency_overrides[plc_versions.get_program_writer] = lambda: writer
    client.app.dependency_overrides[plc_versions.get_program_reader] = lambda: reader
    client.app.dependency_overrides[plc_versions.get_summary_llm] = lambda: state["llm"]
    from v3_harness import FakeSession
    s = FakeSession(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    import store
    line = store.lines.create(s, store.plants.create(s, "Plant 1").id, "Line 4")
    m = store.machines.create(s, line.id, "Capper 1")
    yield SimpleNamespace(c=client, who=who, inst=inst, s=s, line=line, m=m, state=state)
    client.app.dependency_overrides.clear()


def upload(c, mid, data, name="Capper.L5X", note=None, **params):
    files = {"file": (name, data, "application/xml")}
    return c.post(f"/machines/{mid}/plc-versions", files=files, data={"note": note} if note else None, params=params)


def test_import_dedupes_and_diffs_against_the_previous_version(api):
    r = upload(api.c, api.m.id, V1, "Capper_v1.L5X", note="baseline")
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["created"] and first["change"] is None and first["version"]["note"] == "baseline"
    assert first["version"]["controller_name"] == "Capper_Cell" and first["version"]["counts"]["rungs"] == 10
    again = upload(api.c, api.m.id, V1, "renamed.L5X").json()
    assert not again["created"] and again["version"]["id"] == first["version"]["id"]
    second = upload(api.c, api.m.id, V2, "Capper_v2.L5X", source="collector").json()
    assert second["created"] and second["previous_version_id"] == first["version"]["id"]
    assert second["version"]["source"] == "collector"
    assert second["change"]["counts"]["rungs_changed"] == 3
    assert len(api.inst.files) == 2                                     # the same file is stored once
    page = api.c.get(f"/machines/{api.m.id}/plc-versions").json()
    assert [v["filename"] for v in page["items"]] == ["Capper_v2.L5X", "Capper_v1.L5X"]


def test_bad_files_are_refused(api):
    r = upload(api.c, api.m.id, b"<RSLogix5000Content/>", "x.L5X")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_L5X_INVALID"
    assert upload(api.c, uuid.uuid4(), V1).status_code == 404
    api.who.current = principal(scopes=frozenset({"plant:read"}))
    assert upload(api.c, api.m.id, V1).status_code == 403


def test_diff_latest_vs_previous_with_noise_filter(api):
    assert api.c.get(f"/machines/{api.m.id}/plc-diff").status_code == 404
    v1 = upload(api.c, api.m.id, V1).json()["version"]
    assert api.c.get(f"/machines/{api.m.id}/plc-diff").status_code == 404           # only one version
    v2 = upload(api.c, api.m.id, V2).json()["version"]
    d = api.c.get(f"/machines/{api.m.id}/plc-diff").json()
    assert d["from_version"]["id"] == v1["id"] and d["to_version"]["id"] == v2["id"]
    changed = {r["citation"]: r for r in d["rungs"] if r["change"] == "changed"}
    assert changed["MainProgram/Faults rung 3"]["before_text"].startswith("GRT(")
    assert not any(r["noise"] for r in d["rungs"]) and d["noise"]["reordered"] == 1
    assert {(t["name"], t["category"]) for t in d["tags"]} >= {("Jam_Tmr", "preset"), ("Torque_Limit", "setpoint"),
                                                               ("Cap_Eye", "io")}
    assert {m["name"] for m in d["modules"]} == {"AI_Slot3", "DI_Slot4"}
    assert {a["operand"] for a in d["alarms"]} == {"Alarm[12]", "Alarm[13]", "Alarm[14]"}
    full = api.c.get(f"/machines/{api.m.id}/plc-diff", params={"include_noise": "true"}).json()
    assert any(r["change"] == "moved" for r in full["rungs"]) and full["change_id"] == d["change_id"]
    # explicit pair, reversed
    rev = api.c.get(f"/machines/{api.m.id}/plc-diff", params={"from": v2["id"], "to": v1["id"]}).json()
    assert rev["change_id"] != d["change_id"] and rev["counts"]["rungs_added"] == 1
    assert api.c.get(f"/plc-changes/{d['change_id']}").json()["counts"] == d["counts"]
    other = api.c.get(f"/machines/{uuid.uuid4()}/plc-diff", params={"from": v1["id"], "to": v2["id"]})
    assert other.status_code == 404


def test_note_and_sync_from_earlier_imports(api):
    import store
    v1 = upload(api.c, api.m.id, V1).json()["version"]
    r = api.c.patch(f"/plc-versions/{v1['id']}", json={"note": "  after Tuesday's jams  "})
    assert r.json()["note"] == "after Tuesday's jams"
    # an L5X the collector folder watcher uploaded through machine ingest (a document that sourced devices)
    docs = api.inst.documents
    ref = "watched.l5x"
    api.inst.files[f"{api.s.tenant_id}/{ref}"] = V2
    import hashlib
    d = docs.create(api.s, "l5x", "Capper_nightly.L5X", hashlib.sha256(V2).hexdigest(), len(V2), ref)
    junk = docs.create(api.s, "l5x", "broken.L5X", "f" * 64, 5, "broken.l5x")
    api.inst.files[f"{api.s.tenant_id}/broken.l5x"] = b"<nope/>"
    docs.machine_docs[str(api.m.id)] = [d.id, junk.id]
    out = api.c.post(f"/machines/{api.m.id}/plc-versions/sync").json()
    assert (out["added"], out["existing"], out["skipped"]) == (1, 0, 1)
    assert out["versions"][0]["source"] == "sync"
    again = api.c.post(f"/machines/{api.m.id}/plc-versions/sync").json()
    assert (again["added"], again["existing"]) == (0, 1)
    assert store is not None


def test_timeline_flags_a_fault_rate_rise_and_rolls_up_by_line(api):
    t0 = NOW - timedelta(days=20)
    v1 = api.inst.repo.record_version(api.s, api.m.id, sha256="a" * 64, imported_at=t0).version
    upload(api.c, api.m.id, V1)                       # stored file, newest version: not part of this check
    api.inst.repo.versions = [(t, v) for t, v in api.inst.repo.versions if v.id == v1.id]
    v2 = api.inst.repo.record_version(api.s, api.m.id, sha256="b" * 64, imported_at=t0 + timedelta(days=10),
                                      note="jam timer 3 s -> 1.5 s").version
    api.inst.repo.add_downtime(api.s, api.m.id, t0 + timedelta(days=8), code="E-104")
    for h in (2, 20, 40, 70):
        api.inst.repo.add_downtime(api.s, api.m.id, t0 + timedelta(days=10, hours=h), code="E-104")
    api.inst.repo.add_incident(api.s, api.m.id, "Capper jams after Tuesday", t0 + timedelta(days=11), "E-104")
    other = __import__("store").machines.create(api.s, api.line.id, "Labeller")
    api.inst.repo.record_version(api.s, other.id, sha256="c" * 64, imported_at=t0 + timedelta(days=12))

    t = api.c.get(f"/machines/{api.m.id}/plc-timeline", params={"days": 30}).json()
    assert t["scope"] == "machine" and [m["name"] for m in t["machines"]] == ["Capper 1"]
    byid = {v["id"]: v for v in t["versions"]}
    fr = byid[str(v2.id)]["fault_rate"]
    assert (fr["status"], fr["before_count"], fr["after_count"]) == ("rose", 1, 4)
    assert t["flagged"] == [str(v2.id)] and byid[str(v2.id)]["note"] == "jam timer 3 s -> 1.5 s"
    assert len(t["events"]) == 5 and t["incidents"][0]["title"] == "Capper jams after Tuesday"
    assert t["rule"]["key"] == "PLC-CHANGE-FR-1" and "not proof" in t["rule"]["text"]

    line = api.c.get(f"/lines/{api.line.id}/plc-timeline", params={"days": 30}).json()
    assert line["scope"] == "line" and {m["name"] for m in line["machines"]} == {"Capper 1", "Labeller"}
    assert {v["machine_name"] for v in line["versions"]} == {"Capper 1", "Labeller"}
    assert api.c.get(f"/lines/{uuid.uuid4()}/plc-timeline").status_code == 404


def test_attach_to_incident_and_8d(api):
    upload(api.c, api.m.id, V1)
    upload(api.c, api.m.id, V2)
    cid = api.c.get(f"/machines/{api.m.id}/plc-diff").json()["change_id"]
    inc = api.inst.repo.add_incident(api.s, api.m.id, "Jams", NOW - timedelta(hours=1))
    r = api.c.post(f"/plc-changes/{cid}/attach", json={"incident_id": str(inc.id), "note": "started after v2"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["created"] and out["incident_event_added"] and out["url"].endswith(f"?change={cid}")
    (iid, event), = api.inst.incidents.events
    assert iid == inc.id and event.kind == "observation" and "3 rungs changed" in event.text
    again = api.c.post(f"/plc-changes/{cid}/attach", json={"incident_id": str(inc.id)}).json()
    assert not again["created"] and len(api.inst.incidents.events) == 1
    rid = api.inst.repo.add_problem_report(api.s)
    assert api.c.post(f"/plc-changes/{cid}/attach", json={"problem_report_id": str(rid)}).json()["created"]
    d = api.c.get(f"/plc-changes/{cid}").json()
    assert len(d["links"]) == 2
    assert api.c.post(f"/plc-changes/{cid}/attach", json={}).status_code == 422
    assert api.c.post(f"/plc-changes/{cid}/attach", json={"incident_id": str(uuid.uuid4())}).status_code == 404
    # a closed incident keeps the link without a timeline event
    closed = api.inst.repo.add_incident(api.s, api.m.id, "Old", NOW - timedelta(days=3))
    api.inst.incidents.closed.add(closed.id)
    r = api.c.post(f"/plc-changes/{cid}/attach", json={"incident_id": str(closed.id)}).json()
    assert r["created"] and not r["incident_event_added"]


def test_summary_without_and_with_ai(api):
    upload(api.c, api.m.id, V1)
    upload(api.c, api.m.id, V2)
    cid = api.c.get(f"/machines/{api.m.id}/plc-diff").json()["change_id"]
    s = api.c.post(f"/plc-changes/{cid}/summary").json()
    assert s["ai_status"] == "not_configured" and "3 rungs changed" in s["summary"]
    api.state["llm"] = FakeLLM([LLMResponse(text=json.dumps({
        "summary": "Overtorque now also needs the capper running (MainProgram/Faults rung 3). Go online and undo it.",
        "citations": ["MainProgram/Faults rung 3"]}), usage=Usage(10, 10), model="fake")])
    s = api.c.post(f"/plc-changes/{cid}/summary").json()
    assert s["ai_status"] == "ok" and s["citations"] == ["MainProgram/Faults rung 3"]
    assert "online" not in s["summary"] and s["dropped"] == 1
    api.who.current = principal(scopes=frozenset({"plant:read"}))
    assert api.c.post(f"/plc-changes/{cid}/summary").status_code == 403


def test_tenants_are_kept_apart(api):
    v = upload(api.c, api.m.id, V1).json()["version"]
    api.who.current = principal(tenant=TENANT_B, user=USER_B)
    assert api.c.get(f"/machines/{api.m.id}/plc-versions").status_code == 404
    assert api.c.patch(f"/plc-versions/{v['id']}", json={"note": "x"}).status_code == 404
    assert upload(api.c, api.m.id, V2).status_code == 404


# ---- the same routes on Postgres (RLS) --------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.plc_version')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0031_plc_versions.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_routes_on_postgres(engine, monkeypatch):
    from sqlalchemy import text

    from store import incidents, lines, machines, plants, tenant_session

    users = []
    with engine.begin() as conn:
        for name in ("PLC A", "PLC B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            users.append((str(tid), str(uid)))
    with tenant_session(engine, *users[0]) as s:
        m = machines.create(s, lines.create(s, plants.create(s, "P").id, "L").id, "Capper 1")
        inc = incidents.create(s, incidents.IncidentIn(title="Jams since Tuesday", machine_id=m.id))
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(plc_versions.router)
    who.current = principal(tenant=users[0][0], user=users[0][1], scopes=frozenset({"plant:read", "plant:write"}))
    files: dict[str, bytes] = {}
    writer, reader = file_store(files)
    c.app.dependency_overrides[plc_versions.get_program_writer] = lambda: writer
    c.app.dependency_overrides[plc_versions.get_program_reader] = lambda: reader
    assert upload(c, m.id, V1).status_code == 201
    second = upload(c, m.id, V2).json()
    assert second["change"]["counts"]["rungs_changed"] == 3
    d = c.get(f"/machines/{m.id}/plc-diff").json()
    assert d["change_id"] == second["change"]["id"]
    a = c.post(f"/plc-changes/{d['change_id']}/attach", json={"incident_id": str(inc.id)}).json()
    assert a["created"] and a["incident_event_added"]
    with tenant_session(engine, *users[0]) as s:
        evs = incidents.list_events(s, inc.id, kinds=["observation"])
        assert "PLC program change attached" in evs[-1].text
    t = c.get(f"/machines/{m.id}/plc-timeline").json()
    assert len(t["versions"]) == 2 and t["versions"][1]["change_id"] == d["change_id"]
    who.current = principal(tenant=users[1][0], user=users[1][1])
    assert c.get(f"/machines/{m.id}/plc-versions").status_code == 404
    assert c.get(f"/plc-changes/{d['change_id']}").status_code == 404
