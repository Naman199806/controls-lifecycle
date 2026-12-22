"""Coverage for store.project_health over a real Postgres: the facts a project's health is judged from, the weekly
update draft (made once, edited, posted once) and tenant isolation. The rules come from ``rules.project_health``."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from rules import project_health as H
from sqlalchemy import text

from store import lines, plants, project_board, projects, tickets
from store import project_health as PH
from store.errors import StoreInvalidInput, StoreNotFound


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global TODAY
    TODAY = date.today()


def tag() -> str:
    return uuid.uuid4().hex[:6]


def kpi_def(key):
    return SimpleNamespace(name="OEE", unit="%") if key == "oee" else None


def world(s):
    t = tag()
    p = plants.create(s, f"Health plant {t}")
    return p, lines.create(s, p.id, f"Health line {t}")


def series(s, key, kind, owner, values):
    for i, v in enumerate(values):
        start = PH.week_of(TODAY) - timedelta(days=7 * (len(values) - i))
        s.conn.execute(text("insert into kpi_value (tenant_id, kpi_key, owner_kind, owner_id, grain, period_start, value, status, coverage_pct) "
                            "values (:t, :k, :o, :i, 'week', :d, :v, 'live', 100) on conflict do nothing"),
                       {"t": s.tenant_id, "k": key, "o": kind, "i": owner, "d": start, "v": v})


def facts(s, ids):
    return PH.facts(s, ids, H=H, kpi_def=kpi_def)


def test_week_of_is_the_monday():
    assert PH.week_of(date(2026, 12, 18)) == date(2026, 12, 14) and PH.week_of(date(2026, 12, 14)) == date(2026, 12, 14)


def test_facts_cover_own_targets_goals_templates_tickets_and_hide_restricted_ones(a, b):
    with a() as s:
        p, ln = world(s)
        by = (s.user_id, "Ada")
        assert facts(s, []) == {}
        own = projects.create(s, ln.id, title="Own target", kind="improvement", owner_name="Ada", owner_id=s.user_id, status="in_progress",
                              start_date=TODAY - timedelta(days=30), due_date=TODAY + timedelta(days=30), kpi="oee", kpi_baseline=60, kpi_target=80)
        no_base = projects.create(s, ln.id, title="No baseline", kind="improvement", owner_name="Ada", status="planned",
                                  due_date=TODAY + timedelta(days=10), kpi="oee", kpi_target=75)
        movement_only = projects.create(s, ln.id, title="No target", kind="improvement", owner_name="Ada", status="planned", kpi="oee")
        templ = projects.create(s, ln.id, title="A3 project", kind="improvement", owner_name="Ada", status="planned", kpi="oee")
        agreed = projects.create(s, ln.id, title="Goal linked", kind="improvement", owner_name="Ada", status="planned", kpi="oee")
        silent = projects.create(s, ln.id, title="No data", kind="improvement", owner_name="Ada", status="planned", kpi="availability")
        s.conn.execute(text("update project set board = cast(:b as jsonb) where id = :i"), {"b": '{"template": "a3"}', "i": templ.id})
        series(s, "oee", "line", ln.id, [61.0, 64.0, 70.0])
        series(s, "oee", "person", s.user_id, [40.0, 42.0])
        series(s, "verified_minutes", "line", ln.id, [10.0])                                 # the A3 template's own KPI, one point
        # an agreed goal wins over the project's own target; an unagreed one does not
        s.conn.execute(text("insert into goal_period (id, tenant_id, name, starts_on, ends_on) values (:i, :t, :n, :a, :b)"),
                       {"i": (per := uuid.uuid4()), "t": s.tenant_id, "n": f"P{tag()}", "a": TODAY - timedelta(days=60), "b": TODAY + timedelta(days=60)})
        for pid, agreement, target in ((agreed.id, "accepted", 95.0), (own.id, "proposed", 99.0)):
            s.conn.execute(text(
                "insert into goal (id, tenant_id, kpi_key, project_id, owner_kind, owner_id, target, baseline, due, status, title, direction, period_id, "
                "person_id, person_name, agreement, proposed_by, start_on) values (:i, :t, 'oee', :pj, 'person', :l, :tg, 50, :d, 'on_track', 'G', 'up', :p, :u, 'X', "
                ":ag, :u, :st)"),
                {"i": uuid.uuid4(), "t": s.tenant_id, "pj": pid, "l": s.user_id, "tg": target, "d": TODAY + timedelta(days=20), "p": per,
                 "u": s.user_id, "ag": agreement, "st": TODAY - timedelta(days=20)})
        # milestones, tickets (one restricted) and updates
        ms = projects.add_milestone(s, own.id, "Install", TODAY + timedelta(days=5))
        t1 = tickets.create(s, p.id, title="Visible job", by=by, owner=by, line_id=ln.id)
        t2 = tickets.create(s, p.id, title="Restricted job", by=by, owner=by, line_id=ln.id, restricted=True)
        project_board.add_tickets(s, own.id, [t1["id"], t2["id"]])
        s.conn.execute(text("update project_item set milestone_id = :m where project_id = :p"), {"m": ms.id, "p": own.id})
        project_board.add_post(s, own.id, health="on_track", note="ok", author_name="Ada")
        projects.add_update(s, no_base.id, "note", "Went well")
        projects.add_update(s, no_base.id, "status", "Not counted")
        got = facts(s, [own.id, own.id, no_base.id, movement_only.id, templ.id, agreed.id, silent.id])
        assert set(got) == {own.id, no_base.id, movement_only.id, templ.id, agreed.id, silent.id}
        o = got[own.id]
        assert o["inputs"]["kpi"].target == 80.0 and o["inputs"]["kpi"].baseline == 60.0     # the unagreed goal is ignored
        assert o["movement"] == {"label": "OEE", "unit": "%", "previous": 64.0, "latest": 70.0}
        assert [t.number for t in o["inputs"]["tickets"]] == [t1["number"]]                  # the restricted ticket is left out
        assert o["inputs"]["milestones"][0].title == "Install" and o["inputs"]["last_update"] == datetime.now(timezone.utc).date()
        assert got[no_base.id]["inputs"]["kpi"].baseline == 61.0                              # first point stands in for a baseline
        assert got[movement_only.id]["inputs"]["kpi"] is None and got[movement_only.id]["movement"] is not None
        assert got[templ.id]["movement"]["label"] == "verified minutes" and got[templ.id]["movement"]["previous"] == 10.0
        assert got[agreed.id]["inputs"]["kpi"].target == 95.0 and got[agreed.id]["inputs"]["kpi"].baseline == 50.0
        assert got[silent.id] == {**got[silent.id], "movement": None} and got[silent.id]["inputs"]["kpi"] is None
        assert H.assess(today=TODAY, **got[own.id]["inputs"]).health in ("on_track", "at_risk", "off_track")
        ids = [own.id, no_base.id]
    with b() as s:
        assert facts(s, ids) == {}


def test_a_weekly_draft_is_made_once_edited_and_posted_once(a, b):
    with a() as s:
        p, ln = world(s)
        by = (s.user_id, "Ada")
        proj = projects.create(s, ln.id, title="Weekly", kind="improvement", owner_name="Ada", owner_id=s.user_id, status="in_progress",
                               start_date=TODAY - timedelta(days=30), due_date=TODAY + timedelta(days=30), kpi="oee", kpi_baseline=60, kpi_target=80)
        done = projects.create(s, ln.id, title="Not open", kind="improvement", owner_name="Ada", status="idea")
        series(s, "oee", "line", ln.id, [61.0, 64.0])
        ms = projects.add_milestone(s, proj.id, "Last week's milestone", TODAY - timedelta(days=5))
        s.conn.execute(text("update project_milestone set done_on = :d where id = :i"), {"d": PH.week_of(TODAY) - timedelta(days=3), "i": ms.id})
        projects.add_milestone(s, proj.id, "Next one", TODAY + timedelta(days=9))
        closed = tickets.create(s, p.id, title="Closed last week", by=by, owner=by, line_id=ln.id)
        tickets.set_status(s, closed["id"], by, "in_progress")
        tickets.set_status(s, closed["id"], by, "done", close_reason="fixed")
        project_board.add_tickets(s, proj.id, [closed["id"]])
        s.conn.execute(text("update ticket_event set at = :a where ticket_id = :t and kind = 'status'"),
                       {"a": datetime.combine(PH.week_of(TODAY) - timedelta(days=2), datetime.min.time(), timezone.utc), "t": closed["id"]})
        s.conn.execute(text("update ticket set updated_at = :a where id = :t"),
                       {"a": datetime.combine(PH.week_of(TODAY) - timedelta(days=2), datetime.min.time(), timezone.utc), "t": closed["id"]})
        board = project_board.get_board(s, proj.id)
        done_key = next(x["key"] for x in board["statuses"] if x.get("done"))
        project_board.add_item(s, proj.id, title="A finished draft item", status=done_key)
        s.conn.execute(text("update project_item set updated_at = :a where project_id = :p and ticket_id is null"),
                       {"a": datetime.combine(PH.week_of(TODAY) - timedelta(days=1), datetime.min.time(), timezone.utc), "p": proj.id})
        assert PH.get_update(s, proj.id, PH.week_of(TODAY)) is None
        assert PH.ensure_draft(s, done.id, TODAY, H=H, kpi_def=kpi_def) is None            # a project that is not open has none
        d = PH.ensure_draft(s, proj.id, TODAY, H=H, kpi_def=kpi_def)
        assert d.week_start == PH.week_of(TODAY) and not d.edited and d.posted_at is None
        assert f"#{closed['number']} Closed last week" in d.body and "A finished draft item" in d.body
        assert "Last week's milestone" in d.body and "Next one" in d.body and "OEE" in d.body
        again = PH.ensure_draft(s, proj.id, TODAY, H=H, kpi_def=kpi_def)
        assert again.body == d.body                                                          # the same draft, not a second one
        for kw in ({"body": "  ", "health": "on_track"}, {"body": "x" * 2001, "health": "on_track"}, {"body": "ok", "health": "great"}):
            with pytest.raises(StoreInvalidInput):
                PH.edit_draft(s, proj.id, d.week_start, **kw)
        with pytest.raises(StoreNotFound):
            PH.edit_draft(s, proj.id, d.week_start - timedelta(days=7), body="x", health="on_track")
        edited = PH.edit_draft(s, proj.id, d.week_start, body="  My words ", health="at_risk")
        assert edited.body == "My words" and edited.health == "at_risk" and edited.edited
        posted = PH.post_draft(s, proj.id, d.week_start, author_name="Ada")
        assert posted.posted_at is not None
        assert any(x["note"] == "My words" for x in [dict(r._mapping) for r in s.conn.execute(text("select note from project_status_post where project_id = :p"), {"p": proj.id})])
        with pytest.raises(StoreInvalidInput):
            PH.post_draft(s, proj.id, d.week_start, author_name="Ada")
        with pytest.raises(StoreInvalidInput):
            PH.edit_draft(s, proj.id, d.week_start, body="late", health="on_track")
        with pytest.raises(StoreNotFound):
            PH.post_draft(s, proj.id, d.week_start - timedelta(days=7), author_name="Ada")
        assert proj.id in PH.open_project_ids(s) and done.id not in PH.open_project_ids(s)
        assert PH.open_project_ids(s, limit=1) and len(PH.open_project_ids(s, limit=1)) == 1
        PH.set_no_result_reason(s, proj.id, "  Nothing to measure ")
        assert s.conn.execute(text("select no_result_reason from project where id = :i"), {"i": proj.id}).scalar_one() == "Nothing to measure"
        PH.set_no_result_reason(s, proj.id, "   ")
        assert s.conn.execute(text("select no_result_reason from project where id = :i"), {"i": proj.id}).scalar_one() is None
        week, pid = d.week_start, proj.id
    with b() as s:
        assert PH.get_update(s, pid, week) is None
        assert PH.ensure_draft(s, pid, TODAY, H=H, kpi_def=kpi_def) is None
        assert pid not in PH.open_project_ids(s)
        with pytest.raises(StoreNotFound):
            PH.edit_draft(s, pid, week, body="x", health="on_track")
        with pytest.raises(StoreNotFound):
            PH.post_draft(s, pid, week, author_name="B")
