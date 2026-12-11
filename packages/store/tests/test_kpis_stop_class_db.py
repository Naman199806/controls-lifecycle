"""Brief 163 (migration 0073): the stop class is stored and read back; Greek machine names match on import.
Real Postgres with RLS; skipped when no database."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from parser.mes import import_mes
from store import kpis, lines, machines, plants

UTC = timezone.utc

LOG = ("Date,Product code,Stop group,Stop,Stop type,Stop Location,Extra text,Stop start time,Stop end time,"
       "Stop duration (min)\n"
       "2025-10-01,KK200,FAILURE,MECHANICAL FAILURE,Unplanned,CUTTER,-,2025-10-01 08:00,2025-10-01 08:04,3.8\n"
       "2025-10-01,KK200,OPERATIONAL,CLEANING,Planned - Included in OEE,ΞΗΡΑΝΤΗΡΙΟ,-,2025-10-01 09:00,"
       "2025-10-01 09:20,20\n"
       "2025-10-01,KK200,OPERATIONAL,BREAK,Planned - Not included in OEE,CUTTER,-,2025-10-01 10:00,"
       "2025-10-01 11:00,60\n")


@pytest.fixture
def a(engine):
    from store import tenant_session

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Stop class') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return lambda: tenant_session(engine, tid, uid)


def test_stop_class_and_greek_names_round_trip(a):
    with a() as s:
        ln = lines.create(s, plants.create(s, "Brick plant").id, "Heavy clay line")
        cutter = machines.create(s, ln.id, "CUTTER")
        dryer = machines.create(s, ln.id, "Ξηραντήριο")
        imp = kpis.save_import(s, "stops.csv", import_mes(LOG.encode()))
        assert (imp.imported_rows, imp.matched_rows, imp.unmatched) == (3, 3, [])
        evs = kpis.events_for_line(s, ln.id, datetime(2025, 10, 1, tzinfo=UTC), datetime(2025, 10, 2, tzinfo=UTC))
        got = [(e.machine_id, e.reason_text, e.planned, e.oee_loss) for e in evs]
        assert got == [(cutter.id, "MECHANICAL FAILURE", False, True), (dryer.id, "CLEANING", True, True),
                       (cutter.id, "BREAK", True, False)]


def test_writers_that_do_not_set_the_column_get_not_planned(a):
    with a() as s:
        ln = lines.create(s, plants.create(s, "Plant").id, "Line")
        tid = s.tenant_id
        for i, planned in enumerate((True, False)):
            s.conn.execute(text("insert into downtime_event (tenant_id, line_id, natural_key, started_at, ended_at, "
                                "planned) values (:t, :l, :k, :a, :b, :p)"),
                           {"t": tid, "l": ln.id, "k": f"k{i}", "a": datetime(2026, 1, 1, i, tzinfo=UTC),
                            "b": datetime(2026, 1, 1, i, 30, tzinfo=UTC), "p": planned})
        evs = kpis.events_for_line(s, ln.id, datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC))
        assert [(e.planned, e.oee_loss) for e in evs] == [(True, False), (False, True)]


def test_reimport_updates_the_stop_class(a):
    with a() as s:
        ln = lines.create(s, plants.create(s, "Plant").id, "Line")
        machines.create(s, ln.id, "CUTTER")
        kpis.save_import(s, "a.csv", import_mes(LOG.encode()))
        kpis.save_import(s, "a.csv", import_mes(LOG.replace("Planned - Not included in OEE",
                                                            "Planned - Included in OEE").encode()))
        evs = kpis.events_for_line(s, ln.id, datetime(2025, 10, 1, tzinfo=UTC), datetime(2025, 10, 2, tzinfo=UTC))
        assert [e.oee_loss for e in evs if e.reason_text == "BREAK"] == [True]


def test_class_free_upsert_follows_planned_on_update(a):
    # Brief 145's table import upserts with the statement that does not name oee_loss: a re-import that flips
    # planned must not leave a stale class behind.
    from store.kpis import _UPSERT_EVENT

    with a() as s:
        ln = lines.create(s, plants.create(s, "Plant").id, "Line")
        row = dict(t=s.tenant_id, imp=None, l=ln.id, m=None, lref=None, mref="X", key="x|", code=None, text=None,
                   start=datetime(2026, 1, 1, 6, tzinfo=UTC), end=datetime(2026, 1, 1, 7, tzinfo=UTC), row=2,
                   method=None, reason=None)
        for planned in (False, True):
            s.conn.execute(text(_UPSERT_EVENT), {"id": uuid.uuid4(), "planned": planned, **row})
            ev = kpis.events_for_line(s, ln.id, datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC))
            assert [(e.planned, e.oee_loss) for e in ev] == [(planned, not planned)]
