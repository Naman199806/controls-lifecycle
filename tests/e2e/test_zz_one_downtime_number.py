"""E2E (brief 357): one line, one window, every screen's downtime number read and compared.

Line 1 has a stop log and work orders that add up differently: every screen shows the stop log's figure, says so, and
the work orders' total is beside it, never added. Line 2 has work orders only: every screen shows their figure and says
so. A signed handover keeps its numbers when the log grows, and another company gets nothing. Every screen's clock is
set to the same moment, and all stops are on one shift of that day, so the shift, today, the week and the last 7 days
hold the same stops.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). Synthetic data, no network, no LLM.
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
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write"})
DAY = date(2026, 12, 23)                                        # a Wednesday
NOW = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)

# Stop log of line 1: two machines overlap, so adding machine minutes (90) differs from the time stopped (70).
STOPS = [("07:00", "07:30", "Filler", "JAM"), ("07:10", "07:50", "Capper", "E-STOP"), ("09:00", "09:20", "Filler", "JAM")]
LOG_MINUTES, LOG_STOPPED, LOG_STOPS, TOP_LOSS = 90, 70, 3, 50
# Work orders (machine, hour opened, downtime minutes): 105 on each line.
ORDERS = [("Filler", 7, 45), ("Capper", 9, 60)]
WO_MINUTES, WO_STOPS, WO_TOP = 105, 2, 60


def _url(url: str) -> str:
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

            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"no Postgres: {type(e).__name__}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_url(url))
    with eng.connect() as conn:
        fresh = conn.execute(text("select to_regclass('public.tenant')")).scalar() is None
    if fresh:
        from tests.load.localdb import migrate

        migrate(url)
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def company(engine, name: str) -> tuple[str, str]:
    uid = str(uuid.uuid4())
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"{name} {uid[:6]}"}).scalar_one())
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return tid, uid


def seed(engine, tid: str, uid: str):
    from store import lines, machines, org, plants, tenant_session

    with tenant_session(engine, tid, uid) as s:
        plant = plants.create(s, "Sample bottling")
        both = lines.create(s, plant.id, "Bottling line 1")
        orders_only = lines.create(s, plant.id, "Canning line 2")
        for line, suffix in ((both, ""), (orders_only, " 2")):
            ms = {n: machines.create(s, line.id, n + suffix) for n in ("Filler", "Capper")}
            for i, (m, hour, down) in enumerate(ORDERS):
                opened = NOW.replace(hour=hour)
                s.conn.execute(text(
                    "insert into work_order (id, tenant_id, machine_id, external_id, opened_at, closed_at, "
                    "failure_code, description, downtime_minutes, wo_type, match_status) values "
                    "(:id, :t, :m, :x, :o, :c, :f, :d, :dm, 'corrective', 'matched')"),
                    {"id": uuid.uuid4(), "t": tid, "m": ms[m].id, "x": f"WO{suffix.strip()}-{i}", "o": opened,
                     "c": opened + timedelta(minutes=down), "f": f"F{i}", "d": f"{m} stopped", "dm": down})
        # "My lines" lists the lines a person's seat owns
        seat = org.create_position(s, title="Line lead", level="lead", department="production", user_id=uid,
                                   plant_id=str(plant.id), name="Sample Lead", email=f"lead-{uid[:8]}@example.com")
        org.set_ownership(s, seat, [("line", str(both.id)), ("line", str(orders_only.id))])
    return plant, both, orders_only


@pytest.fixture(scope="module")
def client(engine):
    from contextlib import contextmanager

    import api.db
    from api.routes import (carry, cockpit, focus, go_live, handover, kpis, loss_tree, my_lines, pilot,
                            pilot_command, pilot_ready, pilot_week, rollup, shifts, stop_reasons, weekly_review, what_changed)
    from api.routes.v1 import common, reads
    from store import service_session
    from v3_harness import make_client

    @contextmanager
    def staff():                                  # Racklore staff pages read across companies
        with service_session(engine) as s:
            yield s

    mp = pytest.MonkeyPatch()
    mp.setattr(api.db, "get_engine", lambda: engine)
    mp.setattr(rollup, "_now", lambda: NOW + timedelta(days=7))      # its week is the last finished one
    for admin in (go_live, pilot_command, pilot_week):
        mp.setattr(admin, "admin_session", staff)
    mp.setattr(stop_reasons, "get_now", lambda: NOW)
    mp.setattr(loss_tree, "get_now", lambda: NOW)
    routers = (carry, kpis, cockpit, focus, go_live, handover, loss_tree, my_lines, pilot, pilot_command, pilot_ready,
               pilot_week, reads, rollup, shifts, stop_reasons, weekly_review, what_changed)
    c, who = make_client(*[r.router for r in routers])
    over = c.app.dependency_overrides
    over[cockpit.get_cockpit_now] = lambda: NOW
    over[my_lines.get_now] = lambda: NOW
    over[focus.get_focus_today] = lambda: DAY
    over[pilot.get_pilot_today] = lambda: DAY
    over[what_changed.get_what_changed_today] = lambda: DAY
    over[shifts.get_shift_llm] = lambda: None
    over[go_live.get_now] = lambda: NOW
    over[pilot_ready.get_now] = lambda: NOW
    over[pilot_command.get_command_now] = lambda: NOW
    over[pilot_week.get_pilot_week_today] = lambda: DAY
    over[common.read_scope.dependency] = lambda: who.current
    over[common.session_for] = lambda: (lambda: common._real_session(who.current))
    yield c, who
    mp.undo()


def ok(response) -> dict:
    assert response.status_code in (200, 201), response.text
    return response.json()


def screens(c, plant, line) -> dict[str, float]:
    """Downtime minutes of ``line`` as each screen gives them."""
    lid, end = str(line.id), {"end": NOW.isoformat()}
    kpi = ok(c.get(f"/lines/{lid}/kpis", params=end))
    cockpit = ok(c.get(f"/lines/{lid}/cockpit"))["losses"]
    mine = next(x for x in ok(c.get("/my-lines"))["lines"] if x["line_id"] == lid)["downtime"]
    board = ok(c.get(f"/lines/{lid}/meeting", params={"now": NOW.isoformat()}))
    report = ok(c.post(f"/lines/{lid}/shift-reports", params={"now": NOW.isoformat()},
                       json={"start": NOW.replace(hour=6).isoformat()}))
    handover = ok(c.post(f"/lines/{lid}/handovers", json={
        "shift_name": "A", "start_at": NOW.replace(hour=6).isoformat(), "end_at": NOW.replace(hour=14).isoformat()}))
    weekly = ok(c.get(f"/lines/{lid}/weekly-review", params={"week": DAY.isoformat()}))["report"]
    row = next(x for x in ok(c.get(f"/plants/{plant.id}/overview"))["lines"] if x["line_id"] == lid)
    pilot = c.get(f"/lines/{lid}/pilot")
    if pilot.status_code == 404:
        pilot = c.post(f"/lines/{lid}/pilot", json={"start_date": "2026-12-01"})
    tracker = ok(c.get(f"/pilots/{ok(pilot)['id']}/tracker"))
    window = {"start": kpi["window"]["start"], "end": kpi["window"]["end"]}
    return {
        "downtime": ok(c.get(f"/lines/{lid}/downtime", params=window))["minutes"],
        "KPI page": kpi["downtime"]["minutes"],
        "KPI losses": sum(x["minutes"] for x in kpi["pareto_reason"]),
        "KPI reliability": sum(x["downtime_minutes"] for x in kpi["reliability"]),
        "cockpit": cockpit["downtime"]["minutes"],
        "cockpit losses": sum(x["minutes"] for x in cockpit["rows"]),
        "focus home": ok(c.get("/focus/home", params={"line_id": lid}))["numbers"][0]["this_week"],
        "my lines, today": mine["today"],
        "my lines, week": mine["week"],
        "meeting board": board["downtime"]["minutes"],
        "shift report": report["downtime"]["minutes"],
        "handover": handover["numbers"]["downtime"]["minutes"],
        "weekly review": weekly["downtime_minutes"],
        "plant overview": row["downtime_minutes"],
        "pilot tracker": round(tracker["now"]["downtime_hours"] * 60),
    }


def pilot_plan(engine, tid: str, plant, line) -> str:
    """A sample pilot whose first week holds DAY, for the Racklore staff pages."""
    plan = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(text(
            "insert into plan (id, tenant_id, plant_id, line_id, kind, lines, start_date, end_date, status, amount, "
            "calculator_version) values (:id, :t, :p, :l, 'pilot', 1, :sd, :ed, 'active', 0, 'sample')"),
            {"id": plan, "t": tid, "p": plant.id, "l": line.id, "sd": date(2026, 12, 21), "ed": date(2027, 1, 24)})
    return plan


def rest(c, who, engine, tid: str, plant, line) -> dict[str, float]:
    """Brief 364: the places that moved to the one rule after 357."""
    lid = str(line.id)
    window = {"from": (NOW - timedelta(days=7)).isoformat(), "to": NOW.isoformat()}
    with engine.begin() as conn:
        machine_ids = [str(r[0]) for r in conn.execute(text("select id from machine where line_id = :l"), {"l": lid})]
    machine = [ok(c.get(f"/machines/{m}/downtime", params={"end": NOW.isoformat()})) for m in machine_ids]
    rows, cursor = [], None
    while True:
        page = ok(c.get("/v1/stops", params={"line_id": lid, "counted": True, "limit": 2, **window,
                                             **({"cursor": cursor} if cursor else {})}))
        rows += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            break
    plan = pilot_plan(engine, tid, plant, line)
    ready = ok(c.get(f"/lines/{lid}/pilot-ready"))["downtime"]
    health = ok(c.get(f"/lines/{lid}/health"))["downtime"]
    command = ok(c.get(f"/admin/pilot-command/{plan}"))["value"]["downtime"]
    week = ok(c.get(f"/admin/pilots/{plan}"))["downtime"]
    admin_row = next(r for r in ok(c.get("/admin/pilot-health"))["pilots"] if r["plan_id"] == plan)
    return {
        "machine pages": sum(m["minutes"] for m in machine),
        "machine pages, by day": sum(d["minutes"] for m in machine for d in m["days"]),
        "/v1 stops": sum(r["counted_seconds"] for r in rows) / 60,
        "pilot ready": ready["minutes"],
        "line health report": health["minutes"],
        "pilot command": command["minutes"],
        "pilot week": week["minutes"],
        "admin pilot health": admin_row["downtime_minutes_week"],
    }


def test_the_rest_of_the_screens_show_it_too(engine, client):
    c, who = client
    from v3_harness import principal

    tid, uid = company(engine, "The rest")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES | {"admin"})
    plant, both, orders_only = seed(engine, tid, uid)
    rows = "\n".join(f"{DAY} {a},{DAY} {b},{m},{both.name},{r},{r} stop,Unplanned" for a, b, m, r in STOPS)
    log = "Start Time,End Time,Machine,Line,Reason Code,Reason,Category\n" + rows + "\n"
    ok(c.post("/kpis/import", files={"file": ("stops.csv", log.encode(), "text/csv")}))

    for line, minutes, source in ((both, LOG_MINUTES, "stop_log"), (orders_only, WO_MINUTES, "work_orders")):
        seen = rest(c, who, engine, tid, plant, line)
        assert seen == {name: minutes for name in seen}
        v1 = ok(c.get("/v1/stops", params={"line_id": str(line.id), "counted": True,
                                           "from": (NOW - timedelta(days=7)).isoformat(), "to": NOW.isoformat()}))
        assert {r["source"] for r in v1["items"]} == {source}

    from store import line_areas, tenant_session

    with engine.begin() as conn:                # one more stop, on top of another on the same machine
        conn.execute(text(
            "insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, planned) "
            "select gen_random_uuid(), tenant_id, line_id, machine_id, natural_key || '-again', "
            "started_at + interval '10 minutes', ended_at + interval '10 minutes', false "
            "from downtime_event where line_id = :l order by started_at limit 1"), {"l": both.id})
    start, lid = NOW - timedelta(days=7), str(both.id)
    with tenant_session(engine, tid, uid) as s:        # the database adds up what the rule adds up
        sql = line_areas.machine_totals(s, both.id, start, NOW)
    params = {"start": start.isoformat(), "end": NOW.isoformat()}
    ruled = ok(c.get(f"/lines/{lid}/downtime", params=params))["minutes"]
    assert sum(v[1] for v in sql.values()) / 60 == ruled == LOG_MINUTES + 10

    facts = ok(c.get(f"/go-live/plants/{plant.id}/facts"))
    assert facts["first_downtime_minutes"] == LOG_MINUTES + 10 + WO_MINUTES        # each line from its own record
    assert facts["downtime_source"]

    # the views of the stop log: the same total, or empty and saying why
    cov = {line.id: ok(c.get(f"/lines/{line.id}/stop-reasons/coverage")) for line in (both, orders_only)}
    assert (cov[both.id]["downtime_minutes"], cov[both.id]["line_source"]) == (LOG_MINUTES + 10, "stop_log")
    assert (cov[orders_only.id]["downtime_minutes"], cov[orders_only.id]["line_source"]) == (0, "work_orders")
    codes = ok(c.get(f"/plants/{plant.id}/loss-tree/fault-map/unmapped"))
    assert (codes["stop_log_minutes"], codes["work_order_lines"]) == (LOG_MINUTES + 10, [orders_only.name])


def test_work_orders_alone_is_beside_the_stop_log_when_the_baseline_has_no_log(engine, client):
    c, who = client
    from v3_harness import principal

    tid, uid = company(engine, "Like for like")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    _, line, _ = seed(engine, tid, uid)
    with engine.begin() as conn:
        machine = conn.execute(text("select id from machine where line_id = :l limit 1"), {"l": line.id}).scalar_one()
        for days_back in (33, 20, 12):
            opened = NOW - timedelta(days=days_back)
            conn.execute(text(
                "insert into work_order (id, tenant_id, machine_id, external_id, opened_at, closed_at, failure_code, "
                "description, downtime_minutes, wo_type, match_status) values (:id, :t, :m, :x, :o, :c, 'F1', "
                "'Sample stop', 200, 'corrective', 'matched')"),
                {"id": uuid.uuid4(), "t": tid, "m": machine, "x": f"OLD-{days_back}", "o": opened,
                 "c": opened + timedelta(minutes=200)})
    rows = "\n".join(f"2026-12-{d} 07:00,2026-12-{d} 07:10,Filler,{line.name},JAM,Jam,Unplanned" for d in (22, 23))
    log = "Start Time,End Time,Machine,Line,Reason Code,Reason,Category\n" + rows + "\n"
    ok(c.post("/kpis/import", files={"file": ("week.csv", log.encode(), "text/csv")}))

    home = ok(c.get("/focus/home", params={"line_id": str(line.id)}))
    assert home["downtime"]["source"] == "stop_log"
    assert home["work_orders_only"]["this_week"] == WO_MINUTES
    assert home["work_orders_only"]["baseline_week"] > 0


def test_every_screen_shows_the_same_downtime(engine, client):
    c, who = client
    from v3_harness import principal

    tid, uid = company(engine, "One number")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    plant, both, orders_only = seed(engine, tid, uid)

    rows = "\n".join(f"{DAY} {a},{DAY} {b},{m},{both.name},{r},{r} stop,Unplanned" for a, b, m, r in STOPS)
    log = "Start Time,End Time,Machine,Line,Reason Code,Reason,Category\n" + rows + "\n"
    imported = ok(c.post("/kpis/import", files={"file": ("stops.csv", log.encode(), "text/csv")}))
    assert imported["imported_rows"] == 3 and not imported["unmatched"]

    seen = screens(c, plant, both)
    assert seen == {name: LOG_MINUTES for name in seen}
    d = ok(c.get(f"/lines/{both.id}/kpis", params={"end": NOW.isoformat()}))["downtime"]
    assert (d["source"], d["stops"], d["stopped_minutes"]) == ("stop_log", LOG_STOPS, LOG_STOPPED)
    assert d["other"] == {"source": "work_orders", "minutes": WO_MINUTES, "stops": WO_STOPS}
    assert d["difference_minutes"] == WO_MINUTES - LOG_MINUTES
    only = ok(c.get(f"/lines/{both.id}/downtime", params={"start": d["start"], "end": d["end"]}))
    assert only["only_here"] or only["only_there"]

    seen = screens(c, plant, orders_only)
    assert seen == {name: WO_MINUTES for name in seen}
    d = ok(c.get(f"/lines/{orders_only.id}/kpis", params={"end": NOW.isoformat()}))["downtime"]
    assert (d["source"], d["stops"], d["other"]) == ("work_orders", WO_STOPS, None)

    summary = ok(c.get("/kpis/summary", params={"end": NOW.isoformat()}))
    assert summary["downtime_sources"] == {"stop_log": 1, "work_orders": 1}
    assert summary["top_loss"]["minutes"] == max(TOP_LOSS, WO_TOP)


def test_signed_numbers_stay_and_another_company_sees_nothing(engine, client):
    c, who = client
    from v3_harness import principal

    tid, uid = company(engine, "Signed")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    _, line, _ = seed(engine, tid, uid)
    shift = {"shift_name": "A", "start_at": NOW.replace(hour=6).isoformat(), "end_at": NOW.replace(hour=14).isoformat()}
    draft = ok(c.post(f"/lines/{line.id}/handovers", json=shift))
    assert (draft["numbers"]["downtime"]["minutes"], draft["numbers"]["downtime"]["source"]) == (
        WO_MINUTES, "work_orders")
    ok(c.put(f"/handover-carry/handover/{draft['id']}", json={"safety": {"none": True}}))       # brief 359
    ok(c.post(f"/handovers/{draft['id']}/sign", json={"name": "Sample Lead"}))

    log = (f"Start Time,End Time,Machine,Line,Reason Code,Reason,Category\n"
           f"{DAY} 10:00,{DAY} 10:15,Filler,{line.name},JAM,Jam,Unplanned\n")
    ok(c.post("/kpis/import", files={"file": ("late.csv", log.encode(), "text/csv")}))
    assert ok(c.get(f"/handovers/{draft['id']}"))["numbers"]["downtime"]["minutes"] == WO_MINUTES
    assert ok(c.get(f"/lines/{line.id}/kpis", params={"end": NOW.isoformat()}))["downtime"]["minutes"] == 15

    other_tid, other_uid = company(engine, "Someone else")
    who.current = principal(tenant=other_tid, user=other_uid, scopes=SCOPES)
    window = {"start": NOW.replace(hour=0).isoformat(), "end": NOW.isoformat()}
    assert c.get(f"/lines/{line.id}/downtime", params=window).status_code == 404
    assert c.get(f"/lines/{line.id}/kpis").status_code == 404
