"""Pilot focus setting (brief 141) against a real Postgres with RLS. Skipped without a DB.

Each test uses its own tenant so the default (on while the tenant has a pilot) is observable from a clean start."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import focus, lines, plants, tenant_session
from store import pilot as pilot_store
from store import plans


@pytest.fixture
def make_tenant(engine):
    """A fresh tenant with an owner and a plain member: returns (owner session factory, member session factory)."""
    def _make(name: str = "Focus"):
        with engine.begin() as conn:
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"{name} {uuid.uuid4().hex[:6]}"}).scalar_one()
            ids = {}
            for role in ("owner", "member"):
                uid = uuid.uuid4()
                conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
                conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                             {"t": tid, "u": uid, "r": role})
                ids[role] = uid
        return (lambda: tenant_session(engine, tid, ids["owner"]),
                lambda: tenant_session(engine, tid, ids["member"]), ids)
    return _make


def a_line(s, name="Bottling line 2"):
    p = plants.create(s, f"Focus plant {uuid.uuid4().hex[:6]}")
    return lines.create(s, p.id, name)


def test_off_by_default_without_a_pilot(make_tenant):
    owner, member, _ = make_tenant()
    with member() as s:
        got = focus.get_setting(s)
    assert (got.enabled, got.source, got.pilot_line_id) == (False, "default", None)


def test_on_by_default_for_a_tenant_in_a_pilot_plan(make_tenant):
    owner, member, _ = make_tenant()
    with owner() as s:
        line = a_line(s)
        plans.create_plan(s, plant_id=line.plant_id, line_id=line.id, kind="pilot", lines=1,
                          start_date=date(2026, 12, 1), end_date=date(2026, 12, 30), amount=0, currency="USD",
                          calculator_version="test")
    with member() as s:
        got = focus.get_setting(s)
    assert (got.enabled, got.source, got.pilot_line_id) == (True, "pilot", line.id)
    assert got.pilot_line_name == "Bottling line 2"


def test_on_by_default_for_a_pilot_tracker_too(make_tenant):
    owner, _, _ = make_tenant()
    with owner() as s:
        line = a_line(s, "Canning line")
        pilot_store.create_pilot(s, line.id, start_date=date(2026, 12, 1), cost_per_hour=1000,
                                 cost_source="Plant controller, Dec 2026")
        got = focus.get_setting(s)
    assert (got.enabled, got.source, got.pilot_line_id) == (True, "pilot", line.id)


def test_pilot_start_prefers_the_tracker_then_the_plan(make_tenant):
    owner, _, _ = make_tenant()
    with owner() as s:
        line, other = a_line(s), a_line(s, "Other line")
        assert focus.pilot_start(s, line.id) is None
        plans.create_plan(s, plant_id=line.plant_id, line_id=line.id, kind="pilot", lines=1,
                          start_date=date(2026, 12, 3), end_date=date(2027, 1, 1), amount=0, currency="USD",
                          calculator_version="test")
        assert focus.pilot_start(s, line.id) == date(2026, 12, 3)
        pilot_store.create_pilot(s, line.id, start_date=date(2026, 12, 1), cost_per_hour=500, cost_source="Plant")
        assert focus.pilot_start(s, line.id) == date(2026, 12, 1)
        assert focus.pilot_start(s, other.id) is None


def test_a_finished_pilot_does_not_turn_focus_on(make_tenant):
    owner, _, _ = make_tenant()
    with owner() as s:
        line = a_line(s)
        p = plans.create_plan(s, plant_id=line.plant_id, line_id=line.id, kind="pilot", lines=1,
                              start_date=date(2026, 10, 1), end_date=date(2026, 10, 30), amount=0, currency="USD",
                              calculator_version="test")
        plans.set_status(s, p.id, "cancelled")
        got = focus.get_setting(s)
    assert got.enabled is False and got.source == "default"
    assert got.pilot_line_id is None


def test_admin_switches_off_and_on_and_back_to_default(make_tenant):
    owner, member, ids = make_tenant()
    with owner() as s:
        line = a_line(s)
        plans.create_plan(s, plant_id=line.plant_id, line_id=line.id, kind="pilot", lines=1,
                          start_date=date(2026, 12, 1), end_date=date(2026, 12, 30), amount=0, currency="USD",
                          calculator_version="test")
        off = focus.set_enabled(s, False)
        assert (off.enabled, off.source, off.updated_by) == (False, "admin", ids["owner"])
        assert off.pilot_line_id == line.id          # the pilot line is still known for when it is turned on
        assert off.updated_at is not None
    with member() as s:
        assert focus.get_setting(s).enabled is False   # every member sees the admin's choice
    with owner() as s:
        assert focus.set_enabled(s, True).enabled is True
        assert focus.set_enabled(s, True).source == "admin"   # idempotent upsert
        back = focus.clear(s)
    assert (back.enabled, back.source, back.updated_by) == (True, "pilot", None)


def test_member_cannot_write_the_setting(make_tenant):
    owner, member, _ = make_tenant()
    with pytest.raises(DBAPIError):
        with member() as s:
            focus.set_enabled(s, True)
    with owner() as s:
        focus.set_enabled(s, True)
    with member() as s:
        focus.clear(s)                                    # RLS: deletes nothing for a member
    with owner() as s:
        assert focus.get_setting(s).source == "admin"


def test_one_tenant_never_sees_or_changes_another(make_tenant):
    a_owner, _, _ = make_tenant("A")
    b_owner, _, _ = make_tenant("B")
    with a_owner() as s:
        focus.set_enabled(s, True)
    with b_owner() as s:
        assert focus.get_setting(s).source == "default"
        n = s.conn.execute(text("select count(*) from tenant_focus")).scalar_one()
        assert n == 0                                     # A's row is invisible to B
