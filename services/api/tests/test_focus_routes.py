"""Pilot focus routes (brief 141). The numbers are tested as pure functions on synthetic work orders; the routes run on
a real Postgres (all migrations, RLS) and skip without STORE_TEST_DATABASE_URL. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from rules import line_health as lh
from sqlalchemy import text

from api.routes import focus as routes

REPO = Path(__file__).resolve().parents[3]
TODAY = date(2026, 12, 15)
PILOT = date(2026, 12, 1)
SCOPES = frozenset({"plant:read"})


def wo(n, day: date, *, machine="filler", code="F004", minutes=30, repair_min=None, kind="corrective", desc=None):
    opened = datetime.combine(day, datetime.min.time(), timezone.utc) + timedelta(hours=8)
    closed = None if repair_min is False else opened + timedelta(minutes=repair_min if repair_min is not None else minutes)
    return lh.WorkOrderIn(id=f"wo-{n}", machine_id=f"00000000-0000-0000-0000-{abs(hash(machine)) % 10**12:012d}",
                          machine=machine, opened_at=opened, closed_at=closed, failure_code=code, description=desc,
                          downtime_minutes=minutes, type=kind)


# ---- windows --------------------------------------------------------------------------------

def test_windows_with_a_pilot_use_the_30_days_before_it():
    week, base = routes.windows(TODAY, PILOT)
    assert (week.since, week.until, week.days) == (date(2026, 12, 9), TODAY, 7)
    assert (base.since, base.until, base.days) == (date(2026, 11, 1), date(2026, 11, 30), 30)
    assert "2026-12-01" in base.label


def test_windows_without_a_pilot_or_before_it_starts_use_the_30_days_before_this_week():
    for start in (None, date(2027, 1, 5)):
        week, base = routes.windows(TODAY, start)
        assert (base.since, base.until) == (date(2026, 11, 9), date(2026, 12, 8))
        assert "no pilot" in base.label


# ---- the one number --------------------------------------------------------------------------

def test_numbers_downtime_scaled_to_a_week_mttr_as_an_average_and_repeats():
    orders = [
        # baseline (Nov 1-30): 6 stops, 600 minutes, repairs 60 min each, filler F004 repeats twice within 14 days
        wo(1, date(2026, 11, 2), minutes=100, repair_min=60), wo(2, date(2026, 11, 6), minutes=100, repair_min=60),
        wo(3, date(2026, 11, 12), minutes=100, repair_min=60),
        wo(4, date(2026, 11, 20), machine="capper", code="E21", minutes=100, repair_min=60),
        wo(5, date(2026, 11, 25), machine="labeler", code="J1", minutes=100, repair_min=60),
        wo(6, date(2026, 11, 28), machine="packer", code="A1", minutes=100, repair_min=60),
        # not stops: preventive work and an inspection
        wo(7, date(2026, 11, 10), kind="preventive", code=None, minutes=500),
        wo(8, date(2026, 12, 12), kind="inspection", code=None, minutes=500),
        # this week (Dec 9-15): 2 stops, 50 minutes, repairs 20 and 40; capper E21 repeats the Dec 3 stop
        wo(9, date(2026, 12, 3), machine="capper", code="E21", minutes=10, repair_min=10),
        wo(10, date(2026, 12, 10), machine="capper", code="E-21", minutes=20, repair_min=20),
        wo(11, date(2026, 12, 14), machine="labeler", code="J9", minutes=30, repair_min=40),
    ]
    week, base = routes.windows(TODAY, PILOT)
    got = {n.key: n for n in routes.numbers(orders, week, base)}
    dt = got["downtime_minutes"]
    assert (dt.this_week, dt.baseline_week, dt.change, dt.better) == (50.0, 140.0, -90.0, True)   # 600 * 7/30
    mttr = got["mttr_minutes"]
    # downtime / stops, as everywhere (brief 357): 50 / 2 and 600 / 6, not opened -> closed
    assert (mttr.this_week, mttr.baseline_week, mttr.better) == (25.0, 100.0, True)
    rep = got["repeat_stops"]
    assert rep.this_week == 1.0                       # "E-21" is the same code as "E21": one key
    assert rep.baseline_week == round(2 * 7 / 30, 1)  # Nov 6 after Nov 2, Nov 12 after Nov 6
    assert [n.unit for n in got.values()] == ["minutes", "minutes", "stops"]


def test_a_repeat_needs_the_same_machine_and_14_days_or_less():
    w = routes.Window(date(2026, 12, 1), date(2026, 12, 31), "")
    far = [wo(1, date(2026, 12, 1)), wo(2, date(2026, 12, 20))]                     # 19 days apart
    other_machine = [wo(3, date(2026, 12, 1)), wo(4, date(2026, 12, 2), machine="capper")]
    lookback = [wo(5, date(2026, 11, 25)), wo(6, date(2026, 12, 2))]                # the earlier stop is before w
    assert routes.repeat_stops(far, w) == 0
    assert routes.repeat_stops(other_machine, w) == 0
    assert routes.repeat_stops(lookback, w) == 1


def test_empty_history_gives_zeros_and_no_mttr_never_errors():
    week, base = routes.windows(TODAY, PILOT)
    got = {n.key: n for n in routes.numbers([], week, base)}
    assert got["downtime_minutes"].this_week is None and got["downtime_minutes"].better is None   # no source at all
    assert got["mttr_minutes"].this_week is None and got["mttr_minutes"].change is None
    assert routes.notes([], week, base)[0].startswith("No stops in the baseline")
    assert "compare with care" in routes.notes([wo(1, date(2026, 11, 3))], week, base)[0]


def test_fix_first_ranks_by_downtime_then_stops_and_keeps_evidence():
    orders = [
        wo(1, date(2026, 12, 1), minutes=10), wo(2, date(2026, 12, 5), minutes=10), wo(3, date(2026, 12, 9), minutes=10),
        wo(4, date(2026, 12, 10), machine="capper", code="E21", minutes=90),
        wo(5, date(2026, 12, 11), machine="labeler", code="J1", minutes=30),
        wo(6, date(2026, 12, 12), machine="packer", code="A1", minutes=30), wo(7, date(2026, 12, 13), machine="packer", code="A1", minutes=0),
        wo(8, date(2026, 10, 1), machine="old", code="Z", minutes=999),                 # outside the 30 days
    ]
    got = routes.fix_first(orders, TODAY)
    assert [(f.machine, f.fault, f.downtime_minutes, f.stops) for f in got] == [
        ("capper", "E21", 90, 1), ("filler", "F004", 30, 3), ("packer", "A1", 30, 2), ("labeler", "J1", 30, 1)]
    assert got[1].evidence == ["work_order:wo-1", "work_order:wo-2", "work_order:wo-3"]
    assert got[1].last_stop == date(2026, 12, 9)
    assert len(routes.fix_first([wo(i, date(2026, 12, 1), machine=f"m{i}") for i in range(9)], TODAY)) == routes.MAX_FIX_FIRST


def test_validation_without_a_database():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    assert c.put("/focus", json={}).status_code == 422
    assert c.put("/focus", json={"enabled": "maybe"}).status_code == 422
    assert c.get("/focus/home", params={"line_id": "not-a-uuid"}).status_code == 422


def test_the_why_note_explains_the_five_and_how_to_turn_it_off():
    assert all(w in routes.WHY_FIVE for w in ("Home", "Stops", "Line main", "Results", "Review", "More", "turn focus off"))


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
        if raw.execute("select to_regclass('public.tenant_focus')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0064 existed
                files = [REPO / "db" / "migrations" / "0064_focus_mode.sql"]
            for f in files:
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
    c.app.dependency_overrides[routes.get_focus_today] = lambda: TODAY

    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Focus routes {uuid.uuid4().hex[:6]}"}).scalar_one()
        users = {}
        for role in ("owner", "member"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
            users[role] = principal(tenant=str(tid), user=str(uid), scopes=SCOPES)
    return c, who, users, (tid, users["owner"].user_id)


def seed_line(engine, tid, owner_uid, *, pilot=True):
    from store import incidents, lines, machines, plans, plants, tenant_session
    with tenant_session(engine, tid, owner_uid) as s:
        p = plants.create(s, "Focus plant")
        line = lines.create(s, p.id, "Bottling line 2")
        filler = machines.create(s, line.id, "Filler")
        if pilot:
            plans.create_plan(s, plant_id=p.id, line_id=line.id, kind="pilot", lines=1, start_date=PILOT,
                              end_date=PILOT + timedelta(days=29), amount=0, currency="USD", calculator_version="test")
        incidents.create(s, incidents.IncidentIn(title="Filler stopped: F004", machine_id=filler.id,
                                                 severity=2, fault_code="F004"))
        for i, (day, minutes) in enumerate(((date(2026, 11, 3), 120), (date(2026, 11, 10), 60), (date(2026, 12, 10), 30))):
            opened = datetime.combine(day, datetime.min.time(), timezone.utc) + timedelta(hours=8)
            s.conn.execute(text(
                "insert into work_order (id, tenant_id, machine_id, external_id, opened_at, closed_at, failure_code, "
                "description, downtime_minutes, wo_type, match_status) values (:id, :t, :m, :x, :o, :c, 'F004', "
                "'Filler drive fault', :d, 'corrective', 'matched')"),
                {"id": uuid.uuid4(), "t": tid, "m": filler.id, "x": f"WO-{i}", "o": opened,
                 "c": opened + timedelta(minutes=minutes), "d": minutes})
    return line


def test_setting_on_by_default_in_a_pilot_admin_turns_off_member_cannot(app, engine):
    c, who, users, (tid, owner_uid) = app
    who.current = users["member"]
    got = c.get("/focus").json()
    assert (got["enabled"], got["source"], got["can_edit"]) == (False, "default", False)
    line = seed_line(engine, tid, owner_uid)
    got = c.get("/focus").json()
    assert (got["enabled"], got["source"], got["pilot_line_id"]) == (True, "pilot", str(line.id))
    assert got["pilot_line_name"] == "Bottling line 2" and "More" in got["why"]
    assert c.put("/focus", json={"enabled": False}).status_code == 403
    assert c.delete("/focus").status_code == 403

    who.current = users["owner"]
    off = c.put("/focus", json={"enabled": False}).json()
    assert (off["enabled"], off["source"], off["can_edit"]) == (False, "admin", True)
    who.current = users["member"]
    assert c.get("/focus").json()["enabled"] is False
    who.current = users["owner"]
    assert c.put("/focus", json={"enabled": True}).json()["enabled"] is True
    back = c.delete("/focus").json()
    assert (back["enabled"], back["source"]) == (True, "pilot")


def test_focus_home_for_the_pilot_line(app, engine):
    c, who, users, (tid, owner_uid) = app
    who.current = users["member"]
    r = c.get("/focus/home")
    assert r.status_code == 422 and "pilot" in r.json()["detail"].lower()
    line = seed_line(engine, tid, owner_uid)
    home = c.get("/focus/home").json()
    assert home["line_id"] == str(line.id) and home["as_of"] == TODAY.isoformat()
    assert (home["baseline"]["since"], home["baseline"]["until"], home["baseline"]["stops"]) == ("2026-11-01", "2026-11-30", 2)
    assert home["week"]["stops"] == 1
    assert home["week"]["days"] == 7          # a rolling week touches eight dates; the page calls 7 "this week"
    n = {x["key"]: x for x in home["numbers"]}
    assert n["downtime_minutes"]["this_week"] == 30.0 and n["downtime_minutes"]["baseline_week"] == 42.0   # 180 * 7/30
    assert n["mttr_minutes"]["this_week"] == 30.0 and n["mttr_minutes"]["baseline_week"] == 90.0
    assert n["repeat_stops"]["baseline_week"] == round(7 / 30, 1)                  # Nov 10 repeats Nov 3
    assert [s["title"] for s in home["open_stops"]] == ["Filler stopped: F004"]
    assert home["fix_first"][0]["machine"] == "Filler" and home["fix_first"][0]["stops"] == 1
    assert "compare with care" in home["notes"][0]
    assert "rules.downtime" in home["method"]
    assert c.get("/focus/home", params={"line_id": str(uuid.uuid4())}).status_code == 404


def test_focus_home_for_another_tenants_line_is_not_found(app, engine):
    c, who, users, (tid, owner_uid) = app
    line = seed_line(engine, tid, owner_uid)
    from v3_harness import principal
    with engine.begin() as conn:
        other = conn.execute(text("insert into tenant (name) values ('Other focus') returning id")).scalar_one()
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": other, "u": uid})
    who.current = principal(tenant=str(other), user=str(uid), scopes=SCOPES)
    assert c.get("/focus/home", params={"line_id": str(line.id)}).status_code == 404
    assert c.get("/focus").json()["source"] == "default"


def test_a_baseline_from_another_record_is_not_compared():
    """Brief 357: the week is on the stop log, the baseline only on work orders: no change, no better or worse."""
    from types import SimpleNamespace

    from rules import downtime as rule

    day = lambda d, h: datetime(2026, 12, d, h, tzinfo=timezone.utc)  # noqa: E731
    order = SimpleNamespace(id="w1", machine_id=None, machine="Filler", opened_at=day(2, 6), closed_at=None,
                            failure_code="F1", downtime_minutes=40, type="corrective", description="")
    stop = SimpleNamespace(id="s1", line_id="l", machine_id=None, started_at=day(20, 6), ended_at=day(20, 7),
                           planned=False, reason_code="JAM", reason_text=None)
    records = rule.LineRecords(events=[stop], log_first=day(19, 0), log_until=day(23, 0), orders=[order],
                               orders_first=day(2, 6), orders_until=day(2, 6))
    week = routes.Window(date(2026, 12, 17), date(2026, 12, 23), "This week")
    base = routes.Window(date(2026, 12, 1), date(2026, 12, 14), "Baseline")
    got = routes.numbers(records, week, base)
    assert [(n.change, n.better) for n in got] == [(None, None)] * 3
    assert got[0].this_week == 60 and got[0].baseline_week == 20          # both shown, neither converted
