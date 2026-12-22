"""Pilot command center reads (brief 306) on a real Postgres with every migration: a sample pilot over 4 weeks, another
company beside it, every number scoped to the pilot's tenant and line, and adoption that never names a person.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise. All data is synthetic.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from store import ServiceSession, make_engine, service_session
from store import pilot_command as pc

REPO = Path(__file__).resolve().parents[3]
START = date(2027, 1, 4)                                   # a Monday
END = START + timedelta(days=34)
NOW = datetime(2027, 1, 31, 12, 0, tzinfo=timezone.utc)    # pilot day 28: week 4


def at(day: int, hour: int = 10) -> datetime:
    """Pilot day 1 is START; day 0 and below are the baseline."""
    return datetime.combine(START + timedelta(days=day - 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=hour)


def seed(conn) -> dict:
    """One sample pilot with four weeks of records, and a second company whose records must never show up."""
    ids = {k: uuid.uuid4() for k in ("tenant", "plant", "line", "machine", "plan", "op1", "op2", "tech", "eng", "staff",
                                     "other_tenant", "other_plant", "other_line")}

    def x(sql: str, **p):
        conn.execute(text(sql), p)

    for u in ("op1", "op2", "tech", "eng", "staff"):
        x("insert into auth.users (id) values (:a)", a=ids[u])
    for t, pl, li, name in (("tenant", "plant", "line", "Sample Foods"),
                            ("other_tenant", "other_plant", "other_line", "Sample Drinks")):
        x("insert into tenant (id, name) values (:id, :n)", id=ids[t], n=name)
        x("insert into plant (id, tenant_id, name) values (:id, :t, 'Plant North')", id=ids[pl], t=ids[t])
        x("insert into line (id, tenant_id, plant_id, name) values (:id, :t, :p, 'Filler line 3')",
          id=ids[li], t=ids[t], p=ids[pl])
    t, line, plant = ids["tenant"], ids["line"], ids["plant"]
    x("insert into machine (id, tenant_id, line_id, name, category) values (:id, :t, :l, 'Filler', 'other')",
      id=ids["machine"], t=t, l=line)
    x("insert into plan (id, tenant_id, plant_id, line_id, kind, lines, start_date, end_date, status, amount, "
      "calculator_version) values (:id, :t, :p, :l, 'pilot', 1, :sd, :ed, 'active', 0, 'test')",
      id=ids["plan"], t=t, p=plant, l=line, sd=START, ed=END)
    evidence = [{"text": "week 1", "value": 9.0, "added_at": at(5).isoformat()},
                {"text": "week 3", "value": 15.0, "added_at": at(18).isoformat()}]
    x("insert into pilot_criteria (id, tenant_id, plan_id, position, criterion, target, evidence) values "
      "(:id, :t, :p, 0, 'mttr_repeat_faults', 20, cast(:e as jsonb))",
      id=uuid.uuid4(), t=t, p=ids["plan"], e=json.dumps(evidence))
    baseline = {"since": str(START - timedelta(days=30)), "until": str(START - timedelta(days=1)),
                "captured_at": str(START - timedelta(days=1)), "source": "work_orders"}
    x("insert into pilot (id, tenant_id, line_id, start_date, goals, baseline, cost_per_hour, cost_source, created_by) "
      "values (:id, :t, :l, :d, '[]'::jsonb, cast(:b as jsonb), 1000, 'sample', :u)",
      id=uuid.uuid4(), t=t, l=line, d=START, b=json.dumps(baseline), u=ids["eng"])

    # Stops: every 2 days, 30 minutes before the pilot and 45 minutes during it; one planned shutdown in week 2.
    stops = [(d, 30) for d in range(-29, 1, 2)] + [(d, 45) for d in range(1, 28, 2)]
    for i, (day, minutes) in enumerate(stops):
        x("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
          "reason_code, planned) values (:id, :t, :l, :m, :k, :s, :e, :r, false)",
          id=uuid.uuid4(), t=t, l=line, m=ids["machine"], k=f"s{i}", s=at(day), e=at(day) + timedelta(minutes=minutes),
          r=f"F{i % 3}")
    x("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, planned) "
      "values (:id, :t, :l, :m, 'planned', :s, :e, true)", id=uuid.uuid4(), t=t, l=line, m=ids["machine"],
      s=at(10, 6), e=at(10, 8))

    # People: two operators (one active), one technician quiet since day 16, one engineer.
    for user, role, name in (("op1", "operator", "Sample Operator A"), ("op2", "operator", "Sample Operator B"),
                             ("tech", "maintenance", "Sample Technician"), ("eng", "engineer", "Sample Engineer")):
        x("insert into line_member (tenant_id, line_id, user_id, role, display_name, created_at) "
          "values (:t, :l, :u, :r, :n, :c)", t=t, l=line, u=ids[user], r=role, n=name, c=at(-2))
    team = uuid.uuid4()
    x("insert into team (id, tenant_id, plant_id, name) values (:id, :t, :p, 'Maintenance')", id=team, t=t, p=plant)
    x("insert into team_member (team_id, tenant_id, user_id, user_name) values (:g, :t, :u, 'Sample Technician')",
      g=team, t=t, u=ids["tech"])

    def capture(user: str, day: int, note: str):
        x("insert into floor_log (id, tenant_id, machine_id, client_id, content_hash, note, logged_at, logged_by) "
          "values (:id, :t, :m, :c, :h, :n, :at, :u)", id=uuid.uuid4(), t=t, m=ids["machine"], c=uuid.uuid4(),
          h=uuid.uuid4().hex * 2, n=note, at=at(day), u=ids[user])

    capture("op1", 3, "Cleared a jam")
    capture("tech", 16, "Changed a sensor")
    capture("op1", 26, "Adjusted a guide")

    ticket = uuid.uuid4()
    x("insert into ticket (id, tenant_id, plant_id, number, title, kind, status, close_reason, owner_id, owner_name, "
      "line_id, created_by_name) values (:id, :t, :p, 1001, 'Replace star wheel sensor', 'work_order', 'done', 'fixed', "
      ":u, 'Sample Engineer', :l, 'Sample Engineer')", id=ticket, t=t, p=plant, u=ids["eng"], l=line)
    x("insert into ticket_event (id, tenant_id, ticket_id, kind, text, by_user, by_name, at) values "
      "(:id, :t, :k, 'status', 'Status: In progress → Done', :u, 'Sample Engineer', :at)",
      id=uuid.uuid4(), t=t, k=ticket, u=ids["eng"], at=at(27))
    x("insert into ticket (id, tenant_id, plant_id, number, title, priority, owner_id, owner_name, line_id, due_on, "
      "created_by_name) values (:id, :t, :p, 1002, 'Guard latch loose', 'urgent', :u, 'Sample Engineer', :l, :d, "
      "'Sample Engineer')", id=uuid.uuid4(), t=t, p=plant, u=ids["eng"], l=line, d=START + timedelta(days=20))

    x("insert into shift_handover (id, tenant_id, line_id, shift_name, start_at, end_at, status, signed_by, "
      "signed_name, signed_at) values (:id, :t, :l, 'Days', :s, :e, 'signed', :u, 'Sample Engineer', :e)",
      id=uuid.uuid4(), t=t, l=line, s=at(26, 6), e=at(26, 14), u=ids["eng"])
    for week in (0, 1):                                    # weeks 1 and 2 held; week 3 missed; week 4 not yet
        x("insert into review_meeting (id, tenant_id, plant_id, scope_kind, scope_ref, scope_name, week_start, status) "
          "values (:id, :t, :p, 'line', :r, 'Filler line 3', :w, 'closed')",
          id=uuid.uuid4(), t=t, p=plant, r=str(line), w=START + timedelta(weeks=week))

    x("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status, last_seen) "
      "values (:id, :t, :l, 'opcua', 'Sample PLC', 'on', :s)", id=uuid.uuid4(), t=t, l=line, s=NOW - timedelta(hours=6))
    x("insert into fleet_collector (id, tenant_id, site, last_checkin_at) values (:id, :t, 'North', :s)",
      id=uuid.uuid4(), t=t, s=NOW - timedelta(minutes=5))
    x("insert into notification_event (id, tenant_id, event_type, ref_kind, title, dedupe_key, created_at) values "
      "(:id, :t, 'data_quality', 'other', 'A signal looks frozen', 'sample-frozen', :c)",
      id=uuid.uuid4(), t=t, c=NOW - timedelta(days=2))
    for text_, raised, replied, status in (("The list is slow", at(8), at(8, 14), "fixed"),
                                           ("Cannot find my line", at(27), None, "new")):
        x("insert into papercut (id, tenant_id, user_id, text, page, role, status, replied_at, created_at) "
          "values (:id, :t, :u, :x, '/floor', 'operator', :st, :r, :c)",
          id=uuid.uuid4(), t=t, u=ids["op1"], x=text_, st=status, r=replied, c=raised)

    # The other company: an active connection, a stop and a request that must not leak into the first pilot.
    o = ids["other_tenant"]
    x("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status, last_seen) "
      "values (:id, :t, :l, 'opcua', 'Other PLC', 'on', :s)", id=uuid.uuid4(), t=o, l=ids["other_line"], s=NOW)
    x("insert into downtime_event (id, tenant_id, line_id, natural_key, started_at, ended_at) "
      "values (:id, :t, :l, 'other', :s, :e)", id=uuid.uuid4(), t=o, l=ids["other_line"], s=at(3), e=at(3, 11))
    x("insert into papercut (id, tenant_id, user_id, text, page, role, created_at) "
      "values (:id, :t, :u, 'Other request', '/floor', 'operator', :c)", id=uuid.uuid4(), t=o, u=ids["op2"], c=at(5))
    return ids


@pytest.fixture(scope="module")
def seeded():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    sys.path.insert(0, str(REPO))
    sys.path.insert(0, str(REPO / "tests" / "stack"))
    from fresh_db import fresh_database
    from tests.load.localdb import migrate, sqlalchemy_url

    with fresh_database(url, "store_pilot_command") as fresh:
        migrate(fresh)
        engine = make_engine(sqlalchemy_url(fresh))
        with engine.begin() as conn:
            ids = seed(conn)
        yield engine, ids
        engine.dispose()


def test_pilots_and_one_pilot(seeded):
    engine, ids = seeded
    with service_session(engine) as s:
        got = pc.list_pilots(s)
        assert [p.plan_id for p in got] == [ids["plan"]]
        assert pc.list_pilots(s, after=ids["plan"]) == []
        p = pc.get_pilot(s, ids["plan"])
        assert (p.tenant, p.plant, p.line, p.start, p.end) == ("Sample Foods", "Plant North", "Filler line 3", START, END)
        assert pc.get_pilot(s, uuid.uuid4()) is None


def test_four_weeks_of_records_scoped_to_the_pilot(seeded):
    engine, ids = seeded
    with service_session(engine) as s:
        p = pc.get_pilot(s, ids["plan"])
        data = pc.data_health(s, p, since=NOW - timedelta(days=7))
        assert data.connections == [("on", NOW - timedelta(hours=6))]
        assert (data.collectors, data.heartbeat) == (1, NOW - timedelta(minutes=5))
        assert (data.live_sources, data.live_seen, data.guard_fires) == (0, None, 1)

        week = pc.work(s, p, since=at(22, 0), until=NOW)
        assert (week.captures, week.tickets_closed, week.cmms_closed, week.handovers_signed) == (1, 1, 0, 1)
        assert pc.work(s, p, since=at(1, 0), until=NOW).captures == 3

        assert pc.review_weeks(s, p, since=START) == [START, START + timedelta(weeks=1)]
        base = pc.baseline(s, p)
        assert base.values["since"] == str(START - timedelta(days=30)) and base.locked_by == ids["eng"]
        got = pc.stops(s, p, since=at(-29, 0), until=NOW)
        assert (len(got), sum(x.planned for x in got)) == (30, 1)
        assert pc.criteria(s, p) == [pc.CriterionRec(key="mttr_repeat_faults", target=20.0, value=15.0, met=None)]

        sup = pc.support(s, p, today=NOW.date())
        assert (sup.open_tickets, sup.urgent_tickets, sup.overdue_tickets) == (1, 1, 1)
        assert [(r is None, st) for _, r, st in sup.requests] == [(True, "new"), (False, "fixed")]


def test_a_locked_baseline_wins_over_the_captured_one(seeded):
    engine, ids = seeded
    with engine.connect() as conn:
        tx = conn.begin()
        conn.execute(text("insert into pilot_baseline_lock (line_id, tenant_id, window_start, window_end, stops, "
                          "downtime_minutes, locked_at) values (:l, :t, :a, :b, 15, 450, :at)"),
                     {"l": ids["line"], "t": ids["tenant"], "a": START - timedelta(days=28),
                      "b": START - timedelta(days=1), "at": at(-1)})
        s = ServiceSession(conn)
        got = pc.baseline(s, pc.get_pilot(s, ids["plan"]))
        assert got.values == {"since": str(START - timedelta(days=28)), "until": str(START - timedelta(days=1)),
                              "captured_at": at(-1).isoformat()}
        tx.rollback()


def test_adoption_is_counts_per_role_and_team_never_people(seeded):
    engine, ids = seeded
    with service_session(engine) as s:
        p = pc.get_pilot(s, ids["plan"])
        roles = pc.role_activity(s, p, recent=NOW - timedelta(days=7), until=NOW)
        teams = pc.team_activity(s, p, recent=NOW - timedelta(days=7), until=NOW)
    assert {(g.name, g.people, g.active) for g in roles} == {("engineer", 1, 1), ("maintenance", 1, 0), ("operator", 2, 1)}
    assert {g.name: g.last_at for g in roles}["maintenance"] == at(16)
    assert [(g.name, g.people, g.active) for g in teams] == [("Maintenance", 1, 0)]
    shown = json.dumps([asdict(g) for g in (*roles, *teams)], default=str)
    assert "Sample Operator" not in shown and "Sample Technician" not in shown
    assert not any(str(ids[u]) in shown for u in ("op1", "op2", "tech", "eng"))
