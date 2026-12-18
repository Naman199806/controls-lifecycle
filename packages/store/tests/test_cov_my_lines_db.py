"""Coverage for store.my_lines: line cards' reads, the Owner tab, handover, week activity and the summary opt-in."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import text

from store import lines, machines, my_lines as ml, org, plants, tenant_session, tickets


def _tag():
    return uuid.uuid4().hex[:6]


@pytest.fixture
def env(a, engine, tenants):
    me = (tenants[0].user_id, "Admin")
    with a() as s:
        p = plants.create(s, f"ML {_tag()}")
        ln = lines.create(s, p.id, f"Line {_tag()}")
        m = machines.create(s, ln.id, "Filler")
        m2 = machines.create(s, ln.id, "Capper")
    return p, ln, m, m2, me


def test_lines_tickets_projects_stops_facts(a, b, env):
    p, ln, m, m2, me = env
    now = datetime.now(timezone.utc)
    with a() as s:
        assert ml.lines(s, []) == []
        got = ml.lines(s, [str(ln.id), str(uuid.uuid4())])
        assert [(x.id, x.plant_name) for x in got] == [(str(ln.id), p.name)]
        monday = now.date() - timedelta(days=now.date().weekday())
        t_open = tickets.create(s, p.id, title="open", by=me, owner=me, line_id=ln.id, due_on=monday)
        t_mach = tickets.create(s, p.id, title="on machine", by=me, owner=me, machine_id=m.id)
        t_done = tickets.create(s, p.id, title="verified", by=me, owner=me, line_id=ln.id)
        tickets.set_status(s, t_done["id"], me, "done")
        tickets.set_status(s, t_done["id"], me, "verified")
        tickets.create(s, p.id, title="secret", by=me, owner=me, line_id=ln.id, restricted=True)
        rows = ml.tickets(s, str(ln.id), since=monday)
        assert {r.title for r in rows} == {"open", "on machine", "verified"}
        assert ml.tickets(s, str(ln.id), since=monday + timedelta(days=30)) and \
            "verified" not in {r.title for r in ml.tickets(s, str(ln.id), since=monday + timedelta(days=30))}
        # projects
        s.conn.execute(text("insert into project (id, tenant_id, line_id, title, kind, status, owner_name, kpi) "
                            "values (:i, :t, :l, 'Retrofit', 'retrofit', 'in_progress', 'O', 'oee')"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "l": ln.id})
        prs = ml.projects(s, str(ln.id), since=monday)
        assert [x.title for x in prs] == ["Retrofit"] and prs[0].health is None and prs[0].health_note == ""
        # stops waiting
        s.conn.execute(text("insert into downtime_event (tenant_id, machine_id, line_id, natural_key, started_at, ended_at, planned) "
                            "values (:t, :m, :l, :k, :a, :b, false)"),
                       {"t": s.tenant_id, "m": m.id, "l": ln.id, "k": _tag(), "a": now - timedelta(hours=3),
                        "b": now - timedelta(hours=2)})
        assert ml.stops_waiting(s, str(ln.id), now) == 1
        # the facts
        o = ml.load_org(s)
        facts = ml.line_facts(s, o, ml.lines(s, [str(ln.id)])[0], now=now)
        assert facts.name == ln.name and facts.owner_id is None and facts.machines.keys() == {str(m.id), str(m2.id)}
        assert facts.ever is True and facts.stops_waiting == 1 and facts.connected is False and facts.oee is None and facts.oee_goal is None
        assert {x.title for x in facts.tickets} == {"open", "on machine", "verified"}
        assert facts.first_machine in {str(m.id), str(m2.id)} and facts.changes == []
        ho = ml.handover(s, str(ln.id), now=now)
        assert ho == {"report": None, "notes": []}
        wk = ml.week_activity(s, ml.lines(s, [str(ln.id)])[0], now=now)
        assert wk == {"changeovers": 0, "rounds_late": 0, "rounds_skipped": 0}
    with b() as s:
        assert ml.lines(s, [str(ln.id)]) == []
        assert ml.tickets(s, str(ln.id), since=monday) == [] and ml.projects(s, str(ln.id), since=monday) == []
        assert ml.stops_waiting(s, str(ln.id), now) == 0


def test_owner_names_people_and_org_helpers(engine, tenants, a, env):
    p, ln, m, m2, me = env
    boss, rep, dot = (uuid.uuid4() for _ in range(3))
    with engine.begin() as conn:
        for u in (boss, rep, dot):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                         {"t": tenants[0].tenant_id, "u": u})
    with a() as s:
        pb = org.create_position(s, title="Line lead", department="production", user_id=str(boss), name="Boss Person")
        pr = org.create_position(s, title="Operator", department="maintenance", user_id=str(rep), reports_to_position_id=pb)
        pd = org.create_position(s, title="Quality tech", department="quality", user_id=str(dot), name="Dot Ted")
        org.set_ownership(s, pb, [("line", str(ln.id))])
        org.set_dotted(s, pd, [("line", str(ln.id))])
        o = ml.load_org(s)
        assert ml.owned_line_ids(o, str(boss)) == [str(ln.id)] and ml.owned_line_ids(o, str(rep)) == []
        assert ml.person(o, str(boss)) == ("Boss Person", "Production")
        name, dept = ml.person(o, str(uuid.UUID(int=12345)))
        assert name.startswith("Member ") and dept is None
        crew = ml.people(o, str(ln.id))
        assert [(c["tie"], c["title"]) for c in crew] == [("owner", "Line lead"), ("solid", "Operator"), ("dotted", "Quality tech")]
        facts = ml.line_facts(s, o, ml.lines(s, [str(ln.id)])[0], now=datetime.now(timezone.utc))
        assert (facts.owner_id, facts.owner_name, facts.department) == (str(boss), "Boss Person", "Production")


def test_summary_opt_in(engine, tenants, a, b, svc):
    other = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": other})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": other})
    with a() as s:
        assert ml.summary_on(s) is False
        ml.set_summary(s, True)
        ml.set_summary(s, True)
        assert ml.summary_on(s) is True
    with tenant_session(engine, tenants[0].tenant_id, other) as s:
        assert ml.summary_on(s) is False                                  # one person's choice is theirs
        ml.set_summary(s, False)
    with b() as s:
        assert ml.summary_on(s) is False
    with svc() as ss:
        assert ml.summary_users(ss, tenants[0].tenant_id) == [tenants[0].user_id]
        assert ml.summary_users(ss, tenants[1].tenant_id) == []
    with a() as s:
        ml.set_summary(s, False)
        assert ml.summary_on(s) is False
