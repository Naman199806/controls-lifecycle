"""E2E (brief 207): an empty plant is walked through the go-live checklist with the plant simulator until every fact the
checklist reads is in. Then the rehearsal runs on the plant's own stations and tags, its simulated report is stored, and the
admin pilot-health view shows the pilot (and flags one that went quiet).

Real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).
Read-only toward plant systems: the simulator plays the plant and nothing here writes to a PLC, MES or CMMS.
The thresholds in `green()` mirror the fixed rules in apps/web/features/go-live/checklist.ts (unit-tested there).
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "plantsim" / "src"))   # the pure simulator; the CI e2e job does not install plantsim
READ_WRITE = frozenset({"plant:read", "plant:write"})
ADMIN = frozenset({"admin"})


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
        if raw.execute("select to_regclass('public.go_live_rehearsal')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0207_go_live.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def green(f: dict) -> list[str]:
    """The items that are not done yet, by the checklist's rules (same thresholds as checklist.ts)."""
    todo = []
    if not (f["plant_name"] and f["shift_count"] > 0): todo.append("plant_shifts")
    if not f["lines_set_up"] > 0: todo.append("first_line")
    if not (f["class_a_total"] > 0 and f["class_a_ready"] >= f["class_a_total"]): todo.append("machine_records")
    if not (f["teams_total"] > 0 and f["class_a_total"] > 0 and f["class_a_with_owner"] >= f["class_a_total"]): todo.append("team_owners")
    if not (f["connections_mapped"] > 0 and f["signals_mapped"] > 0 and f["signals_live"] > 0): todo.append("data_connected")
    if not f["shifts_with_data"] >= 1: todo.append("shift_of_data")
    if f["first_downtime_minutes"] is None: todo.append("first_downtime")
    if not (f["tickets_routed"] > 0 and f["tickets_accepted"] > 0): todo.append("first_ticket")
    if not (f["book_owner_set"] and f["book_bottleneck_set"] and f["book_has_fault_codes_or_docs"]): todo.append("line_book")
    if not (f["people_invited"] >= 2 and f["roles_in_use"] >= 2): todo.append("people_invited")
    return todo


def test_empty_plant_to_all_green_with_the_simulator(engine, monkeypatch):
    from plantsim import LineSpec, simulate
    from plantsim.rehearse import rehearse
    from v3_harness import make_client, principal

    from api.routes import go_live

    new = lambda: str(uuid.uuid4())  # noqa: E731
    now = datetime.now(timezone.utc)
    ids = {k: new() for k in ("boss", "ravi", "lena", "tenant", "plant", "line", "machine", "station", "team", "conn", "ticket")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        x("insert into tenant (id, name) values (:t, 'E2E go-live')", t=ids["tenant"])
        for k, role in (("boss", "owner"), ("ravi", "member"), ("lena", "member")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            if k == "boss":
                x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=ids["tenant"], u=ids[k], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Lakeside Bottling')", p=ids["plant"], t=ids["tenant"])

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(go_live, "get_engine", lambda: engine)
    cl, who = make_client(go_live.router)
    who.current = principal(tenant=ids["tenant"], user=ids["boss"], scopes=READ_WRITE)
    facts = lambda: cl.get(f"/go-live/plants/{ids['plant']}/facts").json()  # noqa: E731

    # 0. A new plant: nothing but its name. Every item except the plant itself is open; the call itself is read-only.
    f = facts()
    assert f["plant_name"] == "Lakeside Bottling" and f["lines_total"] == 0 and f["line_id"] is None
    assert green(f) == ["plant_shifts", "first_line", "machine_records", "team_owners", "data_connected", "shift_of_data",
                        "first_downtime", "first_ticket", "line_book", "people_invited"]
    assert cl.get(f"/go-live/plants/{uuid.uuid4()}/facts").status_code == 404

    t, p, ln, m = ids["tenant"], ids["plant"], ids["line"], ids["machine"]
    with engine.begin() as c:
        x = lambda sql, **q: c.execute(text(sql), q)  # noqa: E731
        # 1. line, shifts, one critical machine at a station (the bottleneck)
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Line 2')", l=ln, t=t, p=p)
        x("insert into line_shift_calendar (line_id, tenant_id, shifts) values (:l, :t, cast(:s as jsonb))", l=ln, t=t,
          s='[{"name":"A"},{"name":"B"},{"name":"C"}]')
        x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'Filler', 5)", m=m, t=t, l=ln)
        x("insert into line_station (id, tenant_id, line_id, name, position, is_bottleneck) values (:s, :t, :l, 'Filler', 0, true)", s=ids["station"], t=t, l=ln)
        x("insert into station_machine (machine_id, tenant_id, station_id, criticality_class) values (:m, :t, :s, 'A')", m=m, t=t, s=ids["station"])
        x("insert into line_setup (line_id, tenant_id, finished_at) values (:l, :t, now())", l=ln, t=t)
    f = facts()
    assert f["shift_count"] == 3 and f["lines_set_up"] == 1 and f["class_a_total"] == 1 and f["class_a_ready"] == 0
    assert f["line_id"] == ln and f["book_bottleneck_set"] is True
    assert "plant_shifts" not in green(f) and "first_line" not in green(f) and "machine_records" in green(f)

    # 2. machine record: 4 of 9 is not enough, 6 is (nameplate x4, then a manual and wiring)
    with engine.begin() as c:
        x = lambda sql, **q: c.execute(text(sql), q)  # noqa: E731
        x("insert into machine_record (machine_id, tenant_id, vendor, model, catalog_number, serial_number, year_built, voltage, controller, firmware) "
          "values (:m, :t, 'Krones', 'Modulfill', 'MF-1', 'SN1', 2015, '400V', 'CompactLogix', '32.011')", m=m, t=t)
    assert facts()["class_a_ready"] == 0
    with engine.begin() as c:
        for kind in ("manual", "wiring"):
            c.execute(text("insert into machine_record_document (id, tenant_id, machine_id, kind, title, link) values (:i, :t, :m, :k, :k, 'https://example.test/d')"),
                      {"i": new(), "t": t, "m": m, "k": kind})
        c.execute(text("insert into machine_record_fault_code (id, tenant_id, machine_id, code, meaning) values (:i, :t, :m, 'F12', 'Jam at infeed')"), {"i": new(), "t": t, "m": m})
    f = facts()
    assert f["class_a_ready"] == 1 and f["book_has_fault_codes_or_docs"] is True and "machine_records" not in green(f)

    # 3. teams and an owner for the critical machine; the line owner in the line book
    with engine.begin() as c:
        x = lambda sql, **q: c.execute(text(sql), q)  # noqa: E731
        x("insert into team (id, tenant_id, plant_id, name) values (:i, :t, :p, 'Maintenance')", i=ids["team"], t=t, p=p)
        x("insert into machine_owner (id, tenant_id, plant_id, machine_id, team_id, owner_id, owner_name) values (:i, :t, :p, :m, :tm, :u, 'Ravi Menon')",
          i=new(), t=t, p=p, m=m, tm=ids["team"], u=ids["boss"])
        x("insert into line_steward (id, tenant_id, line_id, user_id, role, display_name) values (:i, :t, :l, :u, 'owner', 'Erin')", i=new(), t=t, l=ln, u=ids["boss"])
    f = facts()
    assert f["teams_total"] == 1 and f["class_a_with_owner"] == 1 and f["book_owner_set"] is True
    assert "team_owners" not in green(f) and "line_book" not in green(f)

    # 4. the simulator plays the line for one shift (9 h ago): connection mapped, signals live, readings stored, stops recorded
    spec = LineSpec(seed=3, hours=8, start=now - timedelta(hours=9))
    truth = simulate(spec)
    with engine.begin() as c:
        x = lambda sql, **q: c.execute(text(sql), q)  # noqa: E731
        x("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status, last_seen) values (:i, :t, :l, 'opcua', 'Plantsim OPC UA (simulated)', 'mapped', now())",
          i=ids["conn"], t=t, l=ln)
        for role in ("run_state", "good_count", "reject_count", "fault_code", "speed"):
            x("insert into signal_map (id, tenant_id, connection_id, address, machine_id, role, last_value, last_seen) values (:i, :t, :c, :a, :m, :r, '1', now())",
              i=new(), t=t, c=ids["conn"], a=f"ns=2;s=Filler.{role}", m=m, r=role)
        for e in truth.events:
            addr, v = ("ns=2;s=Filler.run_state", e.state_code) if e.kind == "state" else ("ns=2;s=Filler.good_count", e.good) if e.kind == "count" else (None, None)
            if addr:
                x("insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num) values (:i, :t, :c, :a, :ts, :v)",
                  i=new(), t=t, c=ids["conn"], a=addr, ts=e.ts, v=float(v))
    f = facts()
    assert f["connections_mapped"] == 1 and f["signals_mapped"] == 5 and f["signals_live"] == 5
    assert f["shifts_with_data"] == 1 and f["data_simulated"] is True
    assert "data_connected" not in green(f) and "shift_of_data" not in green(f) and f["first_downtime_minutes"] is None

    with engine.begin() as c:
        for s in truth.stops:
            c.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, planned, reason_code) "
                           "values (:t, :l, :m, :k, :a, :b, false, :c)"),
                      {"t": t, "l": ln, "m": m, "k": f"Filler|Line 2|{s.start.isoformat()}", "a": s.start, "b": s.end, "c": s.reason_code})
    f = facts()
    assert f["first_downtime_minutes"] is not None and abs(f["first_downtime_minutes"] - sum(s.seconds for s in truth.stops) / 60) < len(truth.stops)
    assert "first_downtime" not in green(f)

    # 5. the first ticket is routed to the team, then accepted by its owner
    with engine.begin() as c:
        x = lambda sql, **q: c.execute(text(sql), q)  # noqa: E731
        x("insert into ticket (id, tenant_id, plant_id, number, title, owner_id, owner_name, created_by_name, team_id, machine_id) "
          "values (:i, :t, :p, 1001, 'Jam at infeed stops the filler', :u, 'Erin', 'Erin', :tm, :m)", i=ids["ticket"], t=t, p=p, u=ids["boss"], tm=ids["team"], m=m)
    assert facts()["tickets_routed"] == 1 and facts()["tickets_accepted"] == 0
    with engine.begin() as c:
        c.execute(text("insert into ticket_assignee (ticket_id, tenant_id, user_id, user_name) values (:k, :t, :u, 'Ravi Menon')"), {"k": ids["ticket"], "t": t, "u": ids["boss"]})
    assert facts()["tickets_accepted"] == 1 and "first_ticket" not in green(facts())

    # 6. people: two invited (one member, one pending invite) in two roles
    with engine.begin() as c:
        x = lambda sql, **q: c.execute(text(sql), q)  # noqa: E731
        x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')", t=t, u=ids["ravi"])
        x("insert into member_profile (tenant_id, user_id, persona) values (:t, :u, 'maintenance')", t=t, u=ids["ravi"])
        x("insert into line_member (tenant_id, line_id, user_id, role, display_name) values (:t, :l, :u, 'engineer', 'Lena')", t=t, l=ln, u=ids["lena"])
        x("insert into tenant_invite (tenant_id, email, role, token_hash, expires_at) values (:t, 'lena@example.test', 'member', :h, now() + interval '7 days')", t=t, h="a" * 64)
    f = facts()
    assert f["people_invited"] == 2 and f["roles_in_use"] == 2

    # All ten items green: on SIMULATED data, so the page calls it a rehearsal, not live.
    assert green(f) == [] and f["data_simulated"] is True

    # 7. rehearsal on the plant's own stations and tags; the simulated report is stored and shown back
    setup = cl.get(f"/go-live/plants/{p}/rehearsal-setup").json()
    assert [s["name"] for s in setup["stations"]] == ["Filler"] and len(setup["stations"][0]["tags"]) == 5
    rep = rehearse(setup, seed=3)
    assert rep["passed"] == rep["total"] and rep["simulated"] is True
    assert cl.get(f"/go-live/plants/{p}/rehearsal").json() == {"report": None}
    assert cl.post(f"/go-live/plants/{p}/rehearsal", json={**rep, "simulated": False}).status_code == 422
    assert cl.post(f"/go-live/plants/{p}/rehearsal", json=rep).status_code == 201
    got = cl.get(f"/go-live/plants/{p}/rehearsal").json()["report"]
    assert got["simulated"] is True and got["passed"] == rep["passed"] and "SIMULATED" in got["label"]

    # another tenant sees nothing of this plant (row-level security)
    who.current = principal(tenant=str(uuid.uuid4()), user=str(uuid.uuid4()), scopes=READ_WRITE)
    with engine.begin() as c:
        c.execute(text("insert into tenant (id, name) values (:t, 'Other')"), {"t": who.current.tenant_id})
    assert cl.get(f"/go-live/plants/{p}/facts").status_code == 404
    assert cl.get(f"/go-live/plants/{p}/rehearsal").json() == {"report": None}

    # 8. pilot health (platform admin): the simulated pilot, plus a real one that has gone quiet
    q = {k: new() for k in ("tenant", "plant", "line", "conn", "plan")}
    with engine.begin() as c:
        x = lambda sql, **a: c.execute(text(sql), a)  # noqa: E731
        x("insert into tenant (id, name) values (:t, 'Harbor Packaging')", t=q["tenant"])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Harbor 1')", p=q["plant"], t=q["tenant"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Case packer')", l=q["line"], t=q["tenant"], p=q["plant"])
        x("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status, last_seen) values (:c, :t, :l, 'opcua', 'Filler PLC', 'on', now() - interval '5 days')",
          c=q["conn"], t=q["tenant"], l=q["line"])
        for tenant, plant, line, plan in ((t, p, ln, new()), (q["tenant"], q["plant"], q["line"], q["plan"])):
            x("insert into plan (id, tenant_id, plant_id, line_id, kind, lines, start_date, end_date, status, amount, calculator_version) "
              "values (:i, :t, :p, :l, 'pilot', 1, :s, :e, 'active', 0, 'v1')", i=plan, t=tenant, p=plant, l=line, s=date.today() - timedelta(days=10), e=date.today() + timedelta(days=20))
    monkeypatch.setattr(go_live, "get_engine", lambda: engine)
    who.current = principal(tenant=ids["tenant"], user=ids["boss"], scopes=READ_WRITE)
    assert cl.get("/admin/pilot-health").status_code == 403
    who.current = principal(tenant=ids["tenant"], user=ids["boss"], scopes=ADMIN)
    r = cl.get("/admin/pilot-health")
    assert r.status_code == 200, r.text
    rows = {x["plant"]: x for x in r.json()["pilots"]}
    harbor, lake = rows["Harbor 1"], rows["Lakeside Bottling"]
    assert harbor["quiet"] is True and harbor["days_since_data"] == 5 and harbor["quiet_reason"] == "No data for 5 days" and harbor["simulated"] is False
    assert lake["quiet"] is False and lake["days_since_data"] == 0 and lake["simulated"] is True and lake["open_tickets"] == 1
    assert lake["downtime_minutes_week"] is not None and lake["shifts_with_data"] == 1
    assert [x["plant"] for x in r.json()["pilots"]][0] == "Harbor 1", "the quiet pilot comes first"
