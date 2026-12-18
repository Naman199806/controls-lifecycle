"""Coverage for api.routes.me (brief 267): SqlSource methods over faked store modules, KPI cards, the route's errors."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import store

from api.core.auth import Principal
from api.routes import me
from cov267_api_helpers import READ, WRITE, client_for, install_session, principal, repo
from v3_harness import TENANT_A, USER_A, USER_B

NOW = datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
L1, L2, M1, PLANT = (str(uuid.uuid4()) for _ in range(4))


def _org(dept="maintenance", boss=None, position=True):
    return N(owned_by=lambda me_: [N(kind="line", target_id=L1), N(kind="machine", target_id=M1), N(kind="line", target_id=L2)],
             department_of=lambda me_: N(key=dept) if dept else None, manager_of=lambda me_: boss,
             position_of=lambda me_: "tech" if position else None, people={"boss": N(name="Boss")})


def _source(monkeypatch, org=None):
    s = N(user_id=USER_A, tenant_id=TENANT_A)
    repo(monkeypatch, "org", load=org or _org())
    repo(monkeypatch, "personas", lines_for=[N(line_id=L1)])
    return me.SqlSource(s, NOW)


def test_constructor_collects_owned_and_persona_lines(monkeypatch):
    src = _source(monkeypatch)
    assert src.lines == sorted({L1, L2}) and src.machines == [M1] and src.me == USER_A
    assert src.department() == "maintenance"
    assert _source(monkeypatch, _org(dept=None)).department() is None


def test_line_rows_skip_lines_that_no_longer_exist(monkeypatch):
    src = _source(monkeypatch)
    row = N(name="Line 4", plant_id=PLANT)

    def get(s, lid):
        if str(lid) == L2:
            raise store.StoreNotFound("line")
        return row

    repo(monkeypatch, "lines")
    store.lines.get.side_effect = get
    assert src._line_rows() == {L1: row}
    assert src._line_rows() is src._line_rows()                                  # read once


def test_counts_stops_tickets_pms_rounds_approvals_goals(monkeypatch):
    src = _source(monkeypatch)
    src._plants = {L1: N(name="Line 4", plant_id=PLANT)}
    ob = repo(monkeypatch, "person_onboarding", untagged_stops=3, goals_to_answer=[1, 2])
    assert src.stops() == 3 and ob.untagged_stops.call_args.args[1] == [L1]
    assert src.goals_to_answer() == 2
    tickets = [N(status="in_progress", due_on=NOW.date()), N(status="done", due_on=NOW.date()),
               N(status="new", due_on=None), N(status="todo", due_on=NOW.date() + timedelta(days=1)),
               N(status="waiting", due_on=NOW.date() - timedelta(days=2))]
    repo(monkeypatch, "manager_views", tickets_of=tickets)
    assert src.tickets() == 2
    old = N(id=1, interval_days=7, last_done_at=NOW - timedelta(days=10))
    fresh = N(id=2, interval_days=7, last_done_at=NOW - timedelta(days=1))
    never = N(id=3, interval_days=30, last_done_at=None)
    none = N(id=4, interval_days=0, last_done_at=None)

    def list_tasks(s, status, limit, **where):
        if "machine_id" in where:
            raise store.StoreNotFound("machine")
        return N(items=[old, fresh, never, none, old])

    repo(monkeypatch, "pm_plans")
    store.pm_plans.list_tasks.side_effect = list_tasks
    assert src.pms() == 2
    due = {"periods": [{"start": NOW - timedelta(hours=1), "late_until": NOW + timedelta(hours=1), "finished_at": None}]}
    done = {"periods": [{"start": NOW - timedelta(hours=1), "late_until": NOW + timedelta(hours=1), "finished_at": NOW}]}
    future = {"periods": [{"start": NOW + timedelta(hours=1), "late_until": NOW + timedelta(hours=2), "finished_at": None}]}
    repo(monkeypatch, "rounds", list_rounds={"rounds": [{"section_id": "a", **due}, {"section_id": "b", **done},
                                                       {"section_id": "c", **future}, {"section_id": "a", **due}]})
    assert src.rounds() == 1
    repo(monkeypatch, "line_book", my_acks=[{"change_id": "c1", "id": "a1"}, {"change_id": None, "id": "a2"}],
         list_changes=[{"id": "c1"}, {"id": "c9"}])
    assert src.approvals() == 3                                                  # c1, a2, c9


def test_goals_and_kpis(monkeypatch):
    src = _source(monkeypatch)
    g = lambda pid, period, title: N(person_id=pid, period_id=period, title=title, kpi_key="oee", owner_id=pid, target=0.8,  # noqa: E731
                                     status="on_track")
    sql = N(periods=lambda: [N(id="p1", closed_at=NOW), N(id="p2", closed_at=None)],
            goals=lambda: [g(USER_A, "p1", "Old"), g(USER_A, "p2", "Development: PLC course"), g(USER_B, "p2", "Theirs")])
    monkeypatch.setattr(store, "goals", N(SqlRepo=lambda s: sql), raising=False)
    assert [x.title for x in src.goals()] == ["Development: PLC course"]
    repo(monkeypatch, "kpi_values", kpis_for=["v"])
    assert src.kpis() == ["v"]


def test_wins_off_and_two_quarters(monkeypatch):
    src = _source(monkeypatch)
    from api.routes import contribution as contrib

    modes = {"mode": "on"}
    monkeypatch.setattr(contrib, "SqlSource", lambda s: N(mode=lambda: modes["mode"]))
    monkeypatch.setattr(contrib, "_Plant", lambda recs, period: period)
    seen = []

    def record(plant, person):
        seen.append(plant)
        return {"top_wins": [{"href": f"/w/{len(seen)}", "on": date(2026, 11, len(seen))}]}

    monkeypatch.setattr(contrib, "_record", record)
    got = src.wins()
    assert len(got) == 2 and len(seen) == 2 and seen[0].start > seen[1].start
    modes["mode"] = "off"
    assert src.wins() is None


def test_one_on_one_and_setup(monkeypatch):
    src = _source(monkeypatch, _org(boss="boss"))
    repo(monkeypatch, "manager_views", get_one_on_one=N(notes="Talk pay", last_met_at=NOW))
    assert src.one_on_one() == {"manager": "Boss", "notes": "Talk pay", "last_met_at": NOW}
    src.org.people = {}
    assert src.one_on_one()["manager"] == "My manager"
    assert _source(monkeypatch).one_on_one() is None
    steps = [{"key": "patch", "label": "Patch", "status": "todo"}, {"key": "sign_in", "label": "In", "status": "done"}]
    ob = repo(monkeypatch, "person_onboarding", record={"confirmed_at": NOW, "skipped": ["x"]}, goals_to_answer=[],
              goals_answered=2, steps_for=steps, flow=steps)
    assert src.setup() == [{"key": "patch", "label": "Patch"}]
    done = ob.flow.call_args.args[1]
    assert done == ["sign_in", "patch", "goals"]
    ob.record.return_value = None
    ob.goals_to_answer.return_value = [1]
    src.setup()
    assert ob.flow.call_args.args[1] == ["sign_in"] and ob.flow.call_args.args[2] == []
    assert _source(monkeypatch, _org(position=False)).setup() == []


def test_skills_lists_only_my_signoffs(monkeypatch):
    src = _source(monkeypatch)
    src._plants = {L1: N(name="Line 4", plant_id=PLANT), L2: N(name="Line 5", plant_id=PLANT)}
    people = {L1: [N(id="p1", user_id=uuid.UUID(USER_A)), N(id="p2", user_id=uuid.UUID(USER_B))], L2: [N(id="q", user_id=uuid.UUID(USER_B))]}
    signs = [N(person_id="p1", sop_title="LOTO", signed_at=NOW), N(person_id="p2", sop_title="Other", signed_at=NOW)]
    repo(monkeypatch, "sops", list_people=None, signoffs_for_line=signs)
    store.sops.list_people.side_effect = lambda s, lid: people[str(lid)]
    assert src.skills() == [{"title": "LOTO", "line": "Line 4", "on": NOW.date()}]
    src._plants = {L2: N(name="Line 5", plant_id=PLANT)}
    assert src.skills() is None                                                  # in no skills matrix


def test_cards_prefer_the_value_a_goal_is_on_and_default_to_the_key_name():
    goal = N(kpi_key="oee", owner_id="me", target=0.85, status="behind")
    mine = N(kpi_key="oee", owner_id="me", value=0.8, status="ok", feed_hint=None)
    other = N(kpi_key="oee", owner_id="you", value=0.5, status="ok", feed_hint=None)
    odd = N(kpi_key="custom_thing", owner_id="you", value=1.0, status="ok", feed_hint="import it")
    cards = me._cards([other, mine, odd], [goal])
    assert cards[0]["target"] == 0.85 and cards[0]["value"] == 0.8 and cards[0]["goal_status"] == "behind"
    assert cards[1]["name"] == "custom thing" and cards[1]["unit"] == "" and cards[1]["target"] is None
    unmatched = me._cards([other], [N(kpi_key="oee", owner_id="someone", target=0.9, status="x")])
    assert unmatched[0]["target"] == 0.9                                         # falls back to any goal on that KPI
    many = [N(kpi_key=f"k{i}", owner_id="x", value=i, status="ok", feed_hint=None) for i in range(9)]
    assert len(me._cards(many, [])) == me.CARDS


def test_summary_route_people_only_and_source_failures(monkeypatch):
    install_session(monkeypatch)
    src = N(department=lambda: "production", stops=lambda: 1, tickets=lambda: 2, pms=lambda: 3, rounds=lambda: 4, approvals=lambda: 5,
            goals_to_answer=lambda: 6, goals=lambda: [], wins=lambda: None, kpis=lambda: [], one_on_one=lambda: None,
            setup=lambda: [], skills=lambda: None)

    @contextmanager
    def factory(p, now):
        yield src

    c, who = client_for(me.router, scopes=READ)
    c.app.dependency_overrides[me.get_source_factory] = lambda: factory
    body = c.get("/me/summary").json()
    assert [r["key"] for r in body["today"]] == ["stops", "rounds", "tickets", "pm", "approvals", "goals"]
    assert body["wins"] == {"off": True, "items": []} and body["skills"] is None and body["department_key"] == "production"
    who.current = Principal("service", None, TENANT_A, READ)
    assert c.get("/me/summary").status_code == 403
    who.current = Principal("user", None, TENANT_A, READ)
    assert c.get("/me/summary").status_code == 403
    src.department = lambda: None                                             # no department: the default order
    who.current = principal(scopes=READ)
    assert [r["key"] for r in c.get("/me/summary").json()["today"]][0] == "stops"
    assert isinstance(me.get_source_factory(), type(me._sql_source))


def test_real_factory_opens_a_tenant_session_for_the_caller(monkeypatch):
    opened = install_session(monkeypatch)
    repo(monkeypatch, "org", load=_org())
    repo(monkeypatch, "personas", lines_for=[])
    with me._sql_source(principal(), NOW) as src:
        assert isinstance(src, me.SqlSource)
    assert opened == [(TENANT_A, USER_A)]
