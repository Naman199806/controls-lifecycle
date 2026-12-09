"""E2E (brief 125): management of change, from request to audit register.

Erin (controls) requests a PLC change on the capper, linking the PFMEA row it touches (RPN shown). The rules route
it to the line owner Olga and a controls engineer Carl; Erin can't approve her own change, and Ben (backup) can't
while Olga is present. Both approve -> approved. The collector then uploads the changed program: the seeded PLC
change is detected and linked as evidence (it is dated after the approval) -> implemented; Erin verifies the result
(the KPI check says "not enough data" with no MES rows) -> verified. A second PLC change nobody requested is flagged
"Unapproved change" (never blocked). The register export (CSV and PDF) lists the request with both approvers.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). The routes are the real
``api.routes.moc`` on a local app (the lead registers them in api.main); routing is ``rules.moc_routing``.
No LLM, no network, nothing talks to a PLC.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
TODAY = date(2026, 12, 8)
WRITE = frozenset({"plant:read", "plant:write"})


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
        if raw.execute("select to_regclass('public.moc_request')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0055 existed
                files = [MIGRATIONS / "0055_moc.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def plant(engine):
    """One company: Olga owns the line (and the company), Ben is her backup, Erin requests, Carl is controls."""
    people: dict[str, str] = {}
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"MOC E2E {uuid.uuid4().hex[:6]}"}).scalar_one()
        other = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                             {"n": f"MOC E2E other {uuid.uuid4().hex[:6]}"}).scalar_one()
        for name, role, t in (("olga", "owner", tid), ("ben", "member", tid), ("erin", "member", tid),
                              ("carl", "member", tid), ("zed", "owner", other)):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t, "u": uid, "r": role})
            people[name] = str(uid)
    from store import line_hub, lines, machines, plants, tenant_session
    with tenant_session(engine, tid, people["olga"]) as s:
        p = plants.create(s, "Bottling plant")
        ln = lines.create(s, p.id, "Line 3 capper")
        m = machines.create(s, ln.id, "Capper SC-400")
        line_hub.set_stewards(s, ln.id, [
            line_hub.StewardIn(user_id=uuid.UUID(people["olga"]), role="owner", display_name="Olga Owner"),
            line_hub.StewardIn(user_id=uuid.UUID(people["ben"]), role="backup", display_name="Ben Backup")])
        fid, rid = uuid.uuid4(), uuid.uuid4()
        s.conn.execute(text("insert into fmea (id, tenant_id, family_id, line_id, type, title, revision) "
                            "values (:i, :t, :i, :l, 'pfmea', 'Capper PFMEA', 'A')"),
                       {"i": fid, "t": tid, "l": ln.id})
        s.conn.execute(text("insert into fmea_row (id, tenant_id, fmea_id, position, data, severity, occurrence, "
                            "detection, rpn, ap) values (:r, :t, :f, 0, cast(:d as jsonb), 8, 5, 4, 160, 'H')"),
                       {"r": rid, "t": tid, "f": fid, "d": json.dumps({"item": "Cap torque",
                                                                       "failure_mode": "Cap under-torqued"})})
    return str(tid), people, str(ln.id), str(m.id), str(rid)


def seed_change(engine, tid, user, machine_id, tag):
    """A PLC change as the collector would leave it: two versions and the diff between them (brief 97)."""
    from store import plc_versions, tenant_session
    with tenant_session(engine, tid, user) as s:
        v1 = plc_versions.record_version(s, uuid.UUID(machine_id), sha256=(tag * 63 + "1")[:64], source="collector").version
        v2 = plc_versions.record_version(s, uuid.UUID(machine_id), sha256=(tag * 63 + "2")[:64], source="collector").version
        return str(plc_versions.save_change(s, v1.id, v2.id, {"counts": {"rungs_changed": 3}}).id)


def test_plc_change_request_to_audit_register(engine, plant, monkeypatch):
    from api.routes import moc as routes
    from v3_harness import make_client, principal

    tid, ppl, line_id, machine_id, fmea_row = plant
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_moc_today] = lambda: TODAY

    def as_(name):
        t = tid if name != "zed" else str(engine.connect().execute(
            text("select tenant_id from tenant_member where user_id = :u"), {"u": ppl["zed"]}).scalar_one())
        who.current = principal(tenant=t, user=ppl[name], scopes=WRITE)
        return c

    # a PLC change needs a controls engineer: until Olga designates one, the request waits (unrouted)
    body = {"kind": "plc", "title": "Shorten the jam timer on the capper", "reason": "Jams clear faster than 3 s",
            "machine_ids": [machine_id], "fmea_row_ids": [fmea_row], "risk_notes": "Could nuisance-trip on slow caps",
            "rollback_plan": "Reload Capper_2026-11-24.L5X from the baseline export", "your_name": "Erin Eng",
            "submit": True}
    early = as_("erin").post(f"/lines/{line_id}/moc", json=body).json()
    assert early["routing"]["state"] == "unrouted" and "controls engineer" in " ".join(early["routing"]["reasons"])

    assert as_("erin").put("/moc/controls-engineers", json={"engineers": [
        {"user_id": ppl["carl"], "display_name": "Carl Controls"}]}).status_code == 403    # not an admin
    r = as_("olga").put("/moc/controls-engineers", json={"engineers": [
        {"user_id": ppl["carl"], "display_name": "Carl Controls"}]})
    assert r.status_code == 200 and r.json()["engineers"][0]["display_name"] == "Carl Controls"

    # request it again, now routable: the risk check shows the PFMEA row's RPN
    moc = as_("erin").post(f"/lines/{line_id}/moc", json=body).json()
    assert moc["ref"] != early["ref"] and moc["status"] == "review" and moc["routing"]["state"] == "routed"
    assert [(f["failure_mode"], f["rpn"], f["ap"]) for f in moc["fmea_rows"]] == [("Cap under-torqued", 160, "H")]
    assert moc["max_rpn"] == 160 and moc["machine_names"] == ["Capper SC-400"]
    assert [s["key"] for s in moc["routing"]["slots"]] == ["line_owner", "controls_engineer"]
    assert "ISO 9001:2015 8.5.6" in moc["routing"]["source"] and "IATF 16949:2016 8.5.6.1" in moc["routing"]["source"]
    mid = moc["id"]

    # approvals: not the requester, not the backup while the owner is present, not before the rules say so
    assert as_("erin").post(f"/moc/{mid}/decisions", json={"decision": "approve"}).status_code == 403
    assert as_("ben").post(f"/moc/{mid}/decisions", json={"decision": "approve"}).status_code == 403
    mine = as_("olga").get(f"/moc/{mid}").json()
    assert mine["routing"]["can_decide"] is True and mine["routing"]["pending"] == ["line_owner", "controls_engineer"]
    r = as_("olga").post(f"/moc/{mid}/decisions", json={"decision": "approve"}).json()
    assert r["status"] == "review" and r["routing"]["pending"] == ["controls_engineer"]       # one of two
    r = as_("carl").post(f"/moc/{mid}/decisions", json={"decision": "approve", "comment": "Timer range checked"}).json()
    assert r["status"] == "approved" and r["approved_at"] and r["routing"]["approval"] == "approved"
    assert {a["approver_name"] for a in r["approvals"]} == {"Olga Owner", "Carl Controls"}

    # the collector uploads the changed program (after the approval); a second change was never requested
    approved_change = seed_change(engine, tid, ppl["erin"], machine_id, "a")
    loose_change = seed_change(engine, tid, ppl["erin"], machine_id, "b")
    flagged = as_("olga").get(f"/lines/{line_id}/moc/unapproved").json()
    assert flagged["count"] == 2 and "nothing blocks or changes the PLC" in flagged["note"]
    assert all(i["label"] == "Unapproved change" and i["machine_name"] == "Capper SC-400" for i in flagged["items"])
    assert all([x["ref"] for x in i["candidates"]] == [moc["ref"]] for i in flagged["items"])   # "is it this one?"

    linked = as_("erin").post(f"/moc/{mid}/links", json={"plc_change_id": approved_change,
                                                         "note": "Collector upload, Tuesday"})
    assert linked.status_code == 201, linked.text
    lm = linked.json()
    assert lm["status"] == "implemented" and lm["implemented_at"]
    assert lm["links"][0]["retroactive"] is False and lm["links"][0]["href"].endswith(f"?change={approved_change}")
    flagged = as_("olga").get(f"/lines/{line_id}/moc/unapproved").json()
    assert [i["change_id"] for i in flagged["items"]] == [loose_change] and flagged["count"] == 1
    st = {x["change_id"]: x for x in as_("olga").get("/moc/plc-change-status", params=[
        ("change_id", approved_change), ("change_id", loose_change)]).json()}
    assert st[approved_change]["approved"] and st[approved_change]["label"] == f"Approved: {moc['ref']}"
    assert not st[loose_change]["approved"] and st[loose_change]["label"] == "Unapproved change"

    # only the requester verifies; the KPI check has no MES rows to compare
    assert as_("olga").post(f"/moc/{mid}/verify", json={"note": "ok"}).status_code == 403
    kpi = as_("erin").get(f"/moc/{mid}/kpi-check").json()
    assert kpi["label"] == "not_enough_data" and kpi["oee_points"] is None
    v = as_("erin").post(f"/moc/{mid}/verify", json={"note": "Three shifts, jams down", "kpi_check": True}).json()
    assert v["status"] == "verified" and v["verify_note"] == "Three shifts, jams down"
    assert v["kpi_check"]["label"] == "not_enough_data"

    # the register export lists it with both approvers, and the unapproved change is not in it
    csv_ = as_("olga").get(f"/lines/{line_id}/moc/register", params={"format": "csv"})
    assert csv_.status_code == 200 and csv_.headers["content-type"].startswith("text/csv")
    body_csv = csv_.content.decode("utf-8-sig")
    assert moc["ref"] in body_csv and "Carl Controls; Olga Owner" in body_csv and "verified" in body_csv
    assert "160" in body_csv and "Capper SC-400" in body_csv
    pdf = as_("olga").get(f"/lines/{line_id}/moc/register", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    reg = as_("olga").get(f"/lines/{line_id}/moc/register", params={"format": "json", "status": "verified"}).json()
    assert reg["count"] == 1

    # another company sees none of it
    assert as_("zed").get(f"/moc/{mid}").status_code == 404
    assert as_("zed").get(f"/lines/{line_id}/moc/register").status_code == 404
