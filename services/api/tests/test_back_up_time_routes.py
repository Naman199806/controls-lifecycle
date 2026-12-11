"""Expected back-up time routes (brief 152). The rule is tested in packages/rules; here the routes run on a real
Postgres (all migrations, RLS) and skip without STORE_TEST_DATABASE_URL. Synthetic history only. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import back_up_time as routes

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read"})


def test_validation_without_a_database():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    assert c.get("/back-up-time").status_code == 422                                  # line_id is required
    assert c.get("/back-up-time", params={"line_id": "nope"}).status_code == 422
    assert c.get("/back-up-time/incidents/not-a-uuid").status_code == 422


def test_sql_steps_follow_the_rule_order():
    m = uuid.uuid4()
    assert routes._conds("d", "reason_code", m, "F004") == [
        "d.machine_id = :m and upper(regexp_replace(btrim(d.reason_code), '\\s+', ' ', 'g')) = :f",
        "upper(regexp_replace(btrim(d.reason_code), '\\s+', ' ', 'g')) = :f",
        "d.machine_id = :m", "true"]                    # then any stop of the line (brief 167)
    assert routes._conds("w", "failure_code", None, "F004") == [
        "upper(regexp_replace(btrim(w.failure_code), '\\s+', ' ', 'g')) = :f", "true"]
    assert routes._conds("w", "failure_code", m, None) == ["w.machine_id = :m", "true"]
    assert routes._conds("w", "failure_code", None, None) == ["true"]


# ---- routes on a real database ------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def app(engine, monkeypatch):
    from v3_harness import make_client, principal

    import api.db
    monkeypatch.setattr(api.db, "get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_back_up_now] = lambda: NOW
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Back-up time {uuid.uuid4().hex[:6]}"}).scalar_one()
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    who.current = principal(tenant=str(tid), user=str(uid), scopes=SCOPES)
    return c, who, tid, uid


def _event(s, tid, line, machine, *, days_ago: float, minutes: float, code: str, planned=False, is_open=False):
    start = NOW - timedelta(days=days_ago)
    eid = uuid.uuid4()
    s.conn.execute(text(
        "insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, "
        "planned, is_open, source, live_state) values (:id, :t, :l, :m, :k, :a, :b, :c, :p, :o, :src, :ls)"),
        {"id": eid, "t": tid, "l": line, "m": machine, "k": f"{eid}", "a": start,
         "b": start + timedelta(minutes=minutes), "c": code, "p": planned, "o": is_open,
         "src": "opcua" if is_open else "file", "ls": "stopped" if is_open else None})
    return eid


def _order(s, tid, machine, *, days_ago: float, minutes: int, code: str, kind="corrective", desc="Reset the drive"):
    opened = NOW - timedelta(days=days_ago)
    wid = uuid.uuid4()
    s.conn.execute(text(
        "insert into work_order (id, tenant_id, machine_id, external_id, opened_at, closed_at, failure_code, description, "
        "downtime_minutes, wo_type, match_status) values (:id, :t, :m, :x, :o, :c, :f, :d, :dm, :k, 'matched')"),
        {"id": wid, "t": tid, "m": machine, "x": f"WO-{wid.hex[:6]}", "o": opened, "c": opened + timedelta(hours=1),
         "f": code, "d": desc, "dm": minutes, "k": kind})
    return wid


def seed(engine, tid, uid):
    from store import incidents, lines, machines, plants, tenant_session
    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, "Back-up plant")
        line = lines.create(s, p.id, "Bottling line 2")
        filler = machines.create(s, line.id, "Filler")
        capper = machines.create(s, line.id, "Capper")
        other_line = lines.create(s, p.id, "Line 3")
        other = machines.create(s, other_line.id, "Filler 3")
        ids = [_event(s, tid, line.id, filler.id, days_ago=d, minutes=m, code="F004")
               for d, m in ((1, 30), (3, 40), (5, 45), (8, 55), (13, 300))]
        _event(s, tid, line.id, filler.id, days_ago=400, minutes=5, code="F004")          # over a year ago
        _event(s, tid, line.id, filler.id, days_ago=2, minutes=5, code="F004", planned=True)
        _event(s, tid, other_line.id, other.id, days_ago=2, minutes=5, code="F004")        # another line
        for d, m in ((2, 20), (4, 25), (6, 30)):
            _order(s, tid, capper.id, days_ago=d, minutes=m, code="J12", desc="Cleared the jam")
        _order(s, tid, capper.id, days_ago=7, minutes=99, code="J12", kind="preventive")
        inc = incidents.create(s, incidents.IncidentIn(title="Filler drive fault", machine_id=filler.id,
                                                       fault_code="F004", started_at=NOW - timedelta(days=1),
                                                       downtime_event_id=ids[0]))
        s.conn.execute(text("update incident set status = 'resolved', resolved_at = :r, fix_text = :f where id = :i"),
                       {"r": NOW - timedelta(days=1) + timedelta(minutes=30), "f": "Reset the VFD, cleared F004",
                        "i": inc.id})
        now_inc = incidents.create(s, incidents.IncidentIn(title="Filler stopped: F004", machine_id=filler.id,
                                                           fault_code="f004", started_at=NOW))
    return line, filler, capper, inc, now_inc


def test_estimate_from_the_stop_log_with_the_past_stops_and_their_links(app, engine):
    c, who, tid, uid = app
    line, filler, capper, inc, _ = seed(engine, tid, uid)
    r = c.get("/back-up-time", params={"line_id": str(line.id), "machine_id": str(filler.id), "fault_code": "F004"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["basis"], b["source"], b["count"]) == ("machine_fault", "stop_log", 5)
    assert b["median_minutes"] == 45.0 and b["p25_minutes"] == 40.0 and b["p75_minutes"] == 55.0
    # version 2 (brief 167): the bound is "8 in 10 within X"; 5 stops are too few to calibrate it, and it says so
    assert b["method_version"] == "back-up-time-2" and b["coverage_target"] == 0.8 and b["calibrated_on"] == 0
    assert b["upper_minutes"] == 104.0 and b["short_share"] == 0.0
    assert b["sentence"] == "Usually running again in about 45 min (5 past stops; 8 in 10 within 1 h 44 min)."
    assert any("calibrate" in n for n in b["notes"])
    assert b["machine"] == "Filler" and b["trust_label"] == "Rule estimate"
    first = b["stops"][0]
    assert first["minutes"] == 30.0 and first["fixed_by"] == "Reset the VFD, cleared F004"
    assert first["link"] == f"/incidents/{inc.id}"
    assert b["stops"][1]["link"] == f"/machines/{filler.id}/downtime" and b["stops"][1]["fixed_by"] is None
    assert [s["minutes"] for s in b["stops"]] == [30.0, 40.0, 45.0, 55.0, 300.0]                   # 300 min: kept


def test_work_orders_when_the_stop_log_has_none(app, engine):
    c, who, tid, uid = app
    line, filler, capper, *_ = seed(engine, tid, uid)
    b = c.get("/back-up-time", params={"line_id": str(line.id), "machine_id": str(capper.id),
                                       "fault_code": " j12 "}).json()
    assert (b["basis"], b["source"], b["count"]) == ("machine_fault", "work_orders", 3)
    assert b["median_minutes"] == 25.0 and b["source_label"] == "From stops found in work orders"
    assert {s["fixed_by"] for s in b["stops"]} == {"Cleared the jam"}
    assert b["stops"][0]["link"] == f"/machines/{capper.id}/work-orders"


def test_fallbacks_and_not_enough_history(app, engine):
    c, who, tid, uid = app
    line, filler, capper, *_ = seed(engine, tid, uid)
    b = c.get("/back-up-time", params={"line_id": str(line.id), "machine_id": str(capper.id),
                                       "fault_code": "F004"}).json()
    assert b["basis"] == "line_fault" and b["count"] == 5                     # the filler's F004 stops
    b = c.get("/back-up-time", params={"line_id": str(line.id), "machine_id": str(filler.id),
                                       "fault_code": "NEW1"}).json()
    assert b["basis"] == "machine_any_fault"
    b = c.get("/back-up-time", params={"line_id": str(line.id), "fault_code": "NEW1"}).json()
    assert b["basis"] == "line_any" and b["count"] >= 5                       # any stop of the line (brief 167)
    from store import lines, plants, tenant_session
    with tenant_session(engine, tid, uid) as s:
        empty = lines.create(s, plants.create(s, "Quiet plant").id, "Quiet line")
    b = c.get("/back-up-time", params={"line_id": str(empty.id), "fault_code": "NEW1"}).json()
    assert b["basis"] == "none" and b["median_minutes"] is None and b["sentence"] == "Not enough history yet."
    assert b["stops"] == [] and b["upper_minutes"] is None


def test_incident_uses_its_machine_fault_and_start(app, engine):
    c, who, tid, uid = app
    line, filler, capper, inc, now_inc = seed(engine, tid, uid)
    b = c.get(f"/back-up-time/incidents/{now_inc.id}").json()
    assert b["incident_id"] == str(now_inc.id) and b["line_id"] == str(line.id)
    assert b["at"].startswith("2026-12-10T02:00") and b["count"] == 5
    b = c.get(f"/back-up-time/incidents/{inc.id}").json()          # a day ago: only the 4 stops before it
    assert b["count"] == 4 and all(s["link"] != f"/incidents/{inc.id}" for s in b["stops"])
    assert c.get(f"/back-up-time/incidents/{uuid.uuid4()}").status_code == 404


def test_checks_and_tenant_isolation(app, engine):
    c, who, tid, uid = app
    line, filler, capper, *_ = seed(engine, tid, uid)
    assert c.get("/back-up-time", params={"line_id": str(uuid.uuid4())}).status_code == 404
    assert c.get("/back-up-time", params={"line_id": str(line.id), "machine_id": str(uuid.uuid4())}).status_code == 404
    from v3_harness import principal
    with engine.begin() as conn:
        other = conn.execute(text("insert into tenant (name) values ('Other back-up') returning id")).scalar_one()
        ouid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": ouid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": other, "u": ouid})
        line3 = conn.execute(text("select id from line where tenant_id = :t and name = 'Line 3'"),
                             {"t": tid}).scalar_one()
    r = c.get("/back-up-time", params={"line_id": str(line.id), "machine_id": str(capper.id),
                                       "at": "2026-12-10T02:00:00Z"})
    assert r.status_code == 200
    r = c.get("/back-up-time", params={"line_id": str(line3), "machine_id": str(capper.id)})
    assert r.status_code == 422                                    # capper is not on Line 3
    who.current = principal(tenant=str(other), user=str(ouid), scopes=SCOPES)
    assert c.get("/back-up-time", params={"line_id": str(line.id)}).status_code == 404


# ---- the web's offline samples are the rule's real answers ------------------------------------------

WEB_SAMPLES = REPO / "apps" / "web" / "features" / "back-up-time" / "samples.json"
LINE = uuid.UUID("00000000-0000-0000-0000-00000000a152")
FILLER = "00000000-0000-0000-0000-00000000f152"
CAPPER = "00000000-0000-0000-0000-00000000c152"
FIXES = ["Reset the VFD, cleared F004", "Replaced the star wheel guide", None, "Reset the VFD, cleared F004",
         "Cleaned the bottle-present sensor", "Waited for an electrician: drive replaced"]


def web_samples() -> dict:
    """Synthetic histories for the three states the component shows. Regenerate samples.json with
    `python services/api/tests/test_back_up_time_routes.py` after changing the rule."""
    from rules import back_up_time as bt

    def log(i, days, minutes, machine=FILLER, name="Filler", fault="F004", fix=None):
        start = NOW - timedelta(days=days, hours=i % 5)
        return bt.stop_log_stop(id=f"00000000-0000-0000-0000-{i:012d}", machine_id=machine, machine=name,
                                started_at=start, ended_at=start + timedelta(minutes=minutes), fault_code=fault,
                                fixed_by=fix, link=f"/machines/{machine}/downtime")

    def wo(i, days, minutes, desc):
        opened = NOW - timedelta(days=days, hours=3)
        return bt.work_order_stop(id=f"00000000-0000-0000-0001-{i:012d}", machine_id=CAPPER, machine="Capper",
                                  opened_at=opened, closed_at=opened + timedelta(hours=2), downtime_minutes=minutes,
                                  wo_type="corrective", failure_code="J12", description=desc,
                                  link=f"/machines/{CAPPER}/work-orders")

    filler = [log(i, d, m, fix=FIXES[i]) for i, (d, m) in enumerate(((2, 35), (9, 25), (17, 40), (30, 45), (44, 55),
                                                                   (71, 190)))]
    capper = [wo(i, d, m, t) for i, (d, m, t) in enumerate(((4, 20, "Cleared bottle jam at the infeed"),
                                                            (12, 15, "Jam at the chuck turret, cleared"),
                                                            (25, 30, "Jam: adjusted the cap chute"),
                                                            (40, 25, "Cleared jam, reset the turret")))]
    out = {}
    for key, machine, name, fault, logs, wos in (
            ("estimate", FILLER, "Filler", "F004", filler, []),
            ("fallback", CAPPER, "Capper", "J12", [log(9, 6, 22, CAPPER, "Capper", "J12")], capper),
            ("none", CAPPER, "Capper", "E77", [], [])):
        e = bt.estimate_v2(machine_id=machine, fault_code=fault, at=NOW, stop_log=logs, work_order_stops=wos)
        if key == "fallback":       # ask about the labeller with the capper's fault: same fault on another machine
            e = bt.estimate_v2(machine_id="00000000-0000-0000-0000-00000000e152", fault_code=fault, at=NOW,
                            stop_log=logs, work_order_stops=wos)
            machine, name = "00000000-0000-0000-0000-00000000e152", "Labeler"
        out[key] = routes._out(e, line_id=LINE, machine_id=uuid.UUID(machine), machine=name, fault_code=fault,
                               at=NOW).model_dump(mode="json")
    return out


def test_web_samples_match_the_rule():
    import json
    assert json.loads(WEB_SAMPLES.read_text(encoding="utf-8")) == web_samples()


if __name__ == "__main__":
    import json
    WEB_SAMPLES.write_text(json.dumps(web_samples(), indent=2) + "\n", encoding="utf-8")
