"""Brief 217 end to end on a real Postgres: raw signals -> usage meters -> a plan comes due -> ONE PM ticket, routed ->
running the job again adds nothing -> closing the ticket records the reading and restarts the count. A meter brief 214
flags only suggests. Skipped without a database."""
from __future__ import annotations

import importlib.util
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from store import connections as cn
from store import lines, machines, plants, tickets
from store import usage_meters as um
from worker import jobs_usage_meters as job

_spec = importlib.util.spec_from_file_location(
    "store_db_fixtures", Path(__file__).resolve().parents[2] / "packages" / "store" / "tests" / "conftest.py")
_fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fx)
a, b = _fx.a, _fx.b


# module scoped: tests/e2e/conftest.py gives each module its own empty database
@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    yield from _fx.engine.__wrapped__(_fx._psycopg_url(url))


@pytest.fixture(scope="module")
def tenants(engine):
    return _fx.tenants.__wrapped__(engine)


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW, TODAY
    NOW = datetime.now(timezone.utc).replace(microsecond=0)
    TODAY = NOW.date()


def ago(hours):
    return NOW - timedelta(hours=hours)


def wired_machine(s):
    p = plants.create(s, f"Usage plant {uuid.uuid4().hex[:6]}")
    ln = lines.create(s, p.id, "Line 1")
    m = machines.create(s, ln.id, "Filler")
    c = cn.create(s, ln.id, "opcua", "Line 1 PLC")
    cn.save_map(s, c.id, [cn.MapIn("State", m.id, "run_state"),
                          cn.MapIn("Good", m.id, "good_count", {"ideal_cycle_seconds": 2.0})])
    cn.set_status(s, c.id, "on")
    # running for 49 hours, then stopped an hour ago; the counter reports every 5 min but went silent for 2 h
    signals = [cn.SignalIn("State", ago(50), "running"), cn.SignalIn("State", ago(1), "stopped")]
    count = 0
    for step in range(20 * 12, -1, -1):
        if 48 < step <= 72:
            continue
        signals.append(cn.SignalIn("Good", ago(step / 12), count))
        count += 50
    cn.save_signals(s, c.id, signals, received_at=NOW)
    return p, ln, m


def plan(s, m, title, **every):
    for kind in um.KINDS:
        if every.get(kind):
            um.ensure_meter(s, m.id, kind)
    return um.create_plan(s, m.id, title=title, every={k: every.get(k) for k in (*um.KINDS, "days")},
                          last_done=TODAY - timedelta(days=5), offsets={}, by=(s.user_id, "Mia"))


def test_due_makes_one_ticket_and_closing_it_restarts_the_count(a, b, tenants):
    admin = tenants[0].user_id
    with a() as s:
        _p, _ln, m = wired_machine(s)
        hours = plan(s, m, "Grease the drive", run_hours=40)
        parts = plan(s, m, "Change the nozzle", parts=1000)
    for _ in range(2):                                   # idempotent: a second run makes nothing
        with a() as s:
            job.refresh_machine(s, m.id, NOW, admin)
    with a() as s:
        p = um.get_plan(s, hours.id)
        assert p.ticket_id is not None
        t = tickets.get(s, p.ticket_id)
        assert t["kind"] == "work_order" and t["labels"] == ["pm"] and t["team"] and t["owner_name"] == "Mia"
        meter = {x.kind: x for x in um.meters(s, [m.id])}
        total = sum(um.usage(s, [meter["run_hours"].id], TODAY - timedelta(days=5))[meter["run_hours"].id].values())
        assert total == pytest.approx(47, abs=0.1)       # the 2 h of silence is not counted
        # the counter's 2 h gap makes it "check this": the parts plan is due but only suggested
        assert meter["parts"].check_reason and "gap" in meter["parts"].check_reason
        assert meter["run_hours"].check_reason is None
        assert um.get_plan(s, parts.id).ticket_id is None
        assert um.open_ticket(s, hours.id, by=(admin, "Mia"), why="again") is None
        first = p.ticket_id
    with b() as s:
        with pytest.raises(Exception):
            um.get_plan(s, hours.id)                     # another tenant sees nothing
    with a() as s:
        tickets.set_status(s, first, (admin, "Mia"), "done", close_reason="fixed")
    with a() as s:
        p = um.get_plan(s, hours.id)
        assert p.ticket_id is None and p.base_on == datetime.now(timezone.utc).date()
        [done] = um.services(s, hours.id)
        assert done.used["run_hours"] == pytest.approx(47, abs=0.1) and done.meters["run_hours"] > 0
        job.refresh_machine(s, m.id, NOW, admin)         # counting started again: nothing is due
        assert um.get_plan(s, hours.id).ticket_id is None


def test_hand_readings_drive_a_plan_where_there_is_no_signal(a, tenants):
    with a() as s:
        p = plants.create(s, f"Manual plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Line 1")
        m = machines.create(s, ln.id, "Old press")
        meter = um.ensure_meter(s, m.id, "cycles")
        um.add_manual(s, meter.id, TODAY - timedelta(days=2), 1000, {TODAY - timedelta(days=2): 0.0}, (s.user_id, "Mia"))
        um.add_manual(s, meter.id, TODAY, 1600, {TODAY - timedelta(days=1): 300.0, TODAY: 300.0}, (s.user_id, "Mia"))
        assert um.last_manual(s, meter.id) == (TODAY, 1600)
        cyc = plan(s, m, "Die check", cycles=500)
        job.refresh_machine(s, m.id, NOW, tenants[0].user_id)
        assert um.get_plan(s, cyc.id).ticket_id is not None
        assert um.set_warn_pct(s, p.id, 80) == 80 and um.warn_pct(s, p.id) == 80


def test_the_api_shows_progress_forecast_and_takes_hand_readings(a, tenants, monkeypatch):
    from types import SimpleNamespace as NS

    from api.routes import usage_meters as route
    from store.errors import StoreInvalidInput

    monkeypatch.setattr(route, "tenant_db", lambda _principal: a())
    monkeypatch.setattr(route, "_now", lambda: NOW)   # same day as the test's TODAY, even across midnight
    who = NS(user_id=tenants[0].user_id)
    with a() as s:
        p = plants.create(s, f"API plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Line 1")
        m = machines.create(s, ln.id, "Lathe")
    made = route._create(who, m.id, route.UsagePlanIn(title="Oil change", every_run_hours=100, every_days=30,
                                                      last_done=TODAY - timedelta(days=28), your_name="Mia"))
    assert made.state == "warning" and made.days_left == 2 and "calendar" in made.forecast
    route._reading(who, m.id, "run_hours", route.ReadingIn(reading=500, day=TODAY - timedelta(days=10), your_name="Mia"))
    meters = route._reading(who, m.id, "run_hours", route.ReadingIn(reading=600, your_name="Mia"))
    hours = next(x for x in meters.meters if x.kind == "run_hours")
    assert hours.source == "manual" and hours.total == pytest.approx(100) and hours.readings[0].by_name == "Mia"
    with pytest.raises(StoreInvalidInput):
        route._reading(who, m.id, "run_hours", route.ReadingIn(reading=10, day=TODAY, your_name="Mia"))
    [got] = route._list(who, p.id, None, None, 50).items
    assert got.state == "due" and got.criteria[0].used == pytest.approx(100) and not got.suggest_ticket
    ticketed = route._ticket(who, got.id, "Mia")
    assert ticketed.ticket_number is not None
    assert route._history(who, got.id) == []
    assert route._retire(who, got.id).id == got.id and route._list(who, p.id, None, None, 50).items == []
