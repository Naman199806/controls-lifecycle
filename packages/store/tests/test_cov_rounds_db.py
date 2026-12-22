"""Coverage for store.rounds over a real Postgres: the due list, schedules, recording a finished round (idempotent,
judged here, one ticket per abnormal checkpoint), compliance, trend links, and tenant isolation. Synthetic data only."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import line_book, lines, machines, plants, projects, rounds, routing, tickets
from store.errors import StoreInvalidInput, StoreNotFound


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc).replace(microsecond=0)


def tag() -> str:
    return uuid.uuid4().hex[:6]


def cell(check, type_="", **kw):
    return {"check": check, "type": type_, **kw}


def publish(s, by, *, line_id=None, machine_id=None, title="Morning round", rows=None):
    """An approved (published) `rounds` section, as the book would hold it after its change was approved."""
    page = line_book.ensure_page(s, by, line_id=line_id, machine_id=machine_id)
    sec = line_book.add_section(s, page, "rounds", title, by)
    content = {"columns": [], "rows": [{"id": f"r{i}", "cells": c} for i, c in enumerate(rows, 1)]}
    s.conn.execute(text("update book_section set content = cast(:c as jsonb), version = 1 where id = :i"),
                   {"c": json.dumps(content), "i": sec["id"]})
    s.conn.execute(text("insert into book_section_version (id, tenant_id, section_id, version, title, content, summary, by_name) "
                        "values (:id, :t, :s, 1, :ti, cast(:c as jsonb), 'Approved', 'Test')"),
                   {"id": uuid.uuid4(), "t": s.tenant_id, "s": sec["id"], "ti": title, "c": json.dumps(content)})
    return sec["id"]


def world(s, machine_names=("Filler",)):
    t = tag()
    p = plants.create(s, f"Rounds plant {t}")
    ln = lines.create(s, p.id, f"Rounds line {t}")
    ms = [machines.create(s, ln.id, f"{n} {t}") for n in machine_names]
    return p, ln, ms, t


def answers(**over):
    base = {"r1": {"result": "ok"}, "r2": {"value": 6.0}, "r3": {"choice": "Full"}}
    base.update(over)
    return base


def rows_for(machine_name):
    return [cell("Guard closed", machine=machine_name), cell("Air pressure", "reading", machine=machine_name, min="5.5", max="7", unit="bar"),
            cell("Oil level", "choice", choices="Full, Low", normal="Full", area="Gearbox")]


def run(s, sec, by, cid=None, now=None, **kw):
    now = now or NOW
    kw.setdefault("answers", answers())
    return rounds.record_run(s, section_id=sec, version=1, client_id=cid or f"c-{uuid.uuid4().hex}", started_at=now - timedelta(minutes=5),
                             finished_at=now, period_start=None, scanned=False, by=by, now=now, **kw)


def test_the_list_shows_published_rounds_with_matched_machines(a, b):
    with a() as s:
        p, ln, (m, _), t = world(s, ("Filler", "Packer"))
        by = (s.user_id, "Ada")
        sec = publish(s, by, line_id=ln.id, rows=[cell("Guard closed", machine=m.name), cell("Unknown spot", machine="Nowhere"),
                                                  cell("", ""), cell("Air", "reading", machine=m.name, min="1", max="2")])
        publish(s, by, line_id=ln.id, title="Empty round", rows=[cell("")])                   # no checkpoints: not listed
        got = rounds.list_rounds(s, p.id)
        assert [r["section_id"] for r in got["rounds"]] == [sec]
        cps = got["rounds"][0]["checkpoints"]
        assert cps[0]["machine_id"] == m.id and cps[1]["machine_id"] is None and cps[1]["machine_name"] == "Nowhere"
        assert got["rounds"][0]["machine_ids"] == [m.id] and got["rounds"][0]["schedule"] is None and got["rounds"][0]["periods"] == []
        assert rounds.list_rounds(s, p.id, line_id=uuid.uuid4())["rounds"] == []
        assert [r["section_id"] for r in rounds.list_rounds(s, p.id, line_id=ln.id)["rounds"]] == [sec]
        with pytest.raises(StoreNotFound):
            rounds.list_rounds(s, uuid.uuid4())
    with b() as s:
        with pytest.raises(StoreNotFound):
            rounds.list_rounds(s, p.id)
        with pytest.raises(StoreNotFound):
            rounds.compliance(s, p.id)


def test_a_machine_page_round_puts_every_checkpoint_at_its_machine(a):
    with a() as s:
        p, ln, (m,), t = world(s)
        by = (s.user_id, "Ada")
        publish(s, by, machine_id=m.id, rows=[cell("Anything", machine="Some other name")])
        cps = rounds.list_rounds(s, p.id)["rounds"][0]["checkpoints"]
        assert cps[0]["machine_id"] == m.id and cps[0]["machine_name"] == m.name


def test_scheduling_is_validated_and_lists_periods(a, b):
    with a() as s:
        p, ln, (m,), t = world(s)
        by = (s.user_id, "Ada")
        sec = publish(s, by, line_id=ln.id, rows=rows_for(m.name))
        other_plant = plants.create(s, f"Other {tag()}")
        team = routing.save_team(s, other_plant.id, name="Elsewhere")
        for kw in ({"frequency": "hourly", "team_id": None, "tz": "UTC"}, {"frequency": "daily", "team_id": None, "tz": "Mars/Base"},
                   {"frequency": "daily", "team_id": team, "tz": "UTC"}):
            with pytest.raises(StoreInvalidInput) as e:
                rounds.set_schedule(s, sec, **kw)
            assert e.value.details["round_code"] == "ROUND_INVALID"
        with pytest.raises(StoreNotFound):
            rounds.set_schedule(s, uuid.uuid4(), frequency="daily", team_id=None, tz="UTC")
        mine = routing.save_team(s, p.id, name=f"Ops {tag()}")
        assert rounds.set_schedule(s, sec, frequency="daily", team_id=mine, tz="UTC") == {"frequency": "daily", "team_id": mine, "tz": "UTC"}
        rounds.set_schedule(s, sec, frequency="shift", team_id=None, tz="America/Chicago")     # replaces
        listed = rounds.list_rounds(s, p.id)
        assert listed["rounds"][0]["schedule"]["frequency"] == "shift" and listed["teams"]
        assert listed["rounds"][0]["periods"]                                                  # the next two days
        assert rounds.list_rounds(s, p.id, now=NOW - timedelta(days=30))["rounds"][0]["periods"] == []  # nothing before it was scheduled
    with b() as s:
        with pytest.raises(StoreNotFound):
            rounds.set_schedule(s, sec, frequency="daily", team_id=None, tz="UTC")


def test_a_finished_round_makes_one_ticket_per_abnormal_checkpoint_and_a_retry_changes_nothing(a, b):
    with a() as s:
        p, ln, (m,), t = world(s)
        by = (s.user_id, "Ada")
        sec = publish(s, by, line_id=ln.id, rows=rows_for(m.name))
        clean = run(s, sec, by, cid="same")
        assert clean["status"] == "saved" and clean["findings"] == []
        assert run(s, sec, by, cid="same")["status"] == "duplicate"
        bad = run(s, sec, by, answers=answers(r1={"result": "not_ok", "note": "  Guard loose "}, r2={"value": 9, "note": "Gauge reads high"}, r3={"choice": "Low", "photo_ref": "ph1"}))
        assert [f["label"] for f in bad["findings"]] == ["Guard closed", "Air pressure", "Oil level"]
        assert all(f["ticket_created"] for f in bad["findings"]) and bad["findings"][2]["photo_ref"] == "ph1"
        again = run(s, sec, by, answers=answers(r1={"result": "not_ok", "note": "Still loose"}))
        assert again["findings"][0]["ticket_created"] is False                                  # the open ticket gets a comment
        assert again["findings"][0]["ticket_id"] == bad["findings"][0]["ticket_id"]
        tk = tickets.get(s, bad["findings"][1]["ticket_id"])
        assert "Limits: 5.5 to 7 bar" in tk["description"] and tk["machine_id"] == m.id
        sec_id = sec
    with b() as s:
        with pytest.raises(StoreNotFound):
            run(s, sec_id, (s.user_id, "B"))                                                    # tenant B cannot see A's round


def test_bad_answers_and_clocks_are_refused(a):
    with a() as s:
        p, ln, (m,), t = world(s)
        by = (s.user_id, "Ada")
        sec = publish(s, by, line_id=ln.id, rows=rows_for(m.name))

        def refused(**kw):
            with pytest.raises(StoreInvalidInput) as e:
                run(s, sec, by, **kw)
            return e.value

        assert refused(answers={}).details["checkpoint_id"] == "r1"                          # not answered
        assert refused(answers=answers(r1={"result": "not_ok"})).details["checkpoint_id"] == "r1"   # needs a note or a photo
        assert refused(answers=answers(r2={"value": "abc"})).details["checkpoint_id"] == "r2"       # not a number
        with pytest.raises(StoreInvalidInput):
            rounds.record_run(s, section_id=sec, version=1, client_id="future", started_at=NOW, finished_at=NOW + timedelta(hours=1),
                              period_start=None, scanned=False, answers=answers(), by=by, now=NOW)
        with pytest.raises(StoreInvalidInput):
            rounds.record_run(s, section_id=sec, version=1, client_id="stale", started_at=NOW - timedelta(days=20),
                              finished_at=NOW - timedelta(days=20), period_start=None, scanned=False, answers=answers(), by=by, now=NOW)
        with pytest.raises(StoreNotFound):
            rounds.record_run(s, section_id=sec, version=9, client_id="v9", started_at=NOW, finished_at=NOW, period_start=None,
                              scanned=False, answers=answers(), by=by, now=NOW)
        with pytest.raises(StoreNotFound):
            rounds.record_run(s, section_id=uuid.uuid4(), version=1, client_id="none", started_at=NOW, finished_at=NOW,
                              period_start=None, scanned=False, answers=answers(), by=by, now=NOW)


def test_compliance_counts_done_late_skipped_and_trends_findings_by_machine(a, b):
    with a() as s:
        p, ln, (m,), t = world(s)
        by = (s.user_id, "Ada")
        sec = publish(s, by, line_id=ln.id, rows=rows_for(m.name))
        team = routing.save_team(s, p.id, name=f"Ops {tag()}")
        rounds.set_schedule(s, sec, frequency="daily", team_id=team, tz="UTC")
        s.conn.execute(text("update round_schedule set created_at = :c where section_id = :i"), {"c": NOW - timedelta(days=10), "i": sec})
        yesterday = (NOW - timedelta(days=1)).replace(hour=12)
        day = yesterday.replace(hour=0, minute=0)
        done = rounds.record_run(s, section_id=sec, version=1, client_id="d1", started_at=yesterday, finished_at=yesterday,
                                 period_start=day, scanned=True, answers=answers(r1={"result": "not_ok", "note": "loose"}), by=by, now=NOW)
        assert done["findings"]
        old = NOW - timedelta(days=3, hours=-6)
        rounds.record_run(s, section_id=sec, version=1, client_id="d2", started_at=old, finished_at=old, period_start=None,
                          scanned=False, answers=answers(r1={"result": "not_ok", "note": "loose again"}), by=by, now=NOW)
        pr = projects.create(s, ln.id, title="Fix guard", kind="improvement", owner_name="Ada", owner_id=s.user_id)
        tk = done["findings"][0]["ticket_id"]
        rounds.link_trend(s, section_id=sec, checkpoint_id="r1", machine_id=m.id, ticket_id=tk, project_id=None, by=by)
        rounds.link_trend(s, section_id=sec, checkpoint_id="r1", machine_id=m.id, ticket_id=None, project_id=pr.id, by=by)
        got = rounds.compliance(s, p.id, days=7)
        assert got["days"] == 7 and len(got["rounds"]) == 1
        r = got["rounds"][0]
        assert r["team_name"].startswith("Ops") and r["totals"]["done"] >= 1 and r["totals"]["skipped"] >= 1
        assert got["teams"][0]["team_name"] == r["team_name"]
        trend = got["trends"][0]
        assert trend["checkpoint_id"] == "r1" and trend["count"] == 2 and sum(trend["weeks"]) == 2 and len(trend["links"]) == 2
        assert trend["machine_name"] == m.name and trend["ticket_number"]
        assert rounds.compliance(s, p.id, days=0)["days"] == 1 and rounds.compliance(s, p.id, days=999)["days"] == rounds.MAX_COMPLIANCE_DAYS
        assert rounds.compliance(s, p.id, line_id=uuid.uuid4())["rounds"] == []
        # a round with no schedule is not judged, and a plant without rounds has nothing
        publish(s, by, machine_id=m.id, title="Unscheduled", rows=[cell("Look")])
        assert len(rounds.compliance(s, p.id)["rounds"]) == 1
        assert rounds.compliance(s, plants.create(s, f"Quiet {tag()}").id) == {"days": 14, "rounds": [], "teams": [], "trends": []}


def test_trend_links_need_exactly_one_target_the_caller_can_open(a, b):
    with a() as s:
        p, ln, (m,), t = world(s)
        by = (s.user_id, "Ada")
        sec = publish(s, by, line_id=ln.id, rows=rows_for(m.name))
        tk = tickets.create(s, p.id, title="Some ticket", by=by, owner=by)["id"]
        for kw in ({"ticket_id": None, "project_id": None}, {"ticket_id": tk, "project_id": uuid.uuid4()}):
            with pytest.raises(StoreInvalidInput):
                rounds.link_trend(s, section_id=sec, checkpoint_id="r1", machine_id=None, by=by, **kw)
        with pytest.raises(StoreNotFound):
            rounds.link_trend(s, section_id=uuid.uuid4(), checkpoint_id="r1", machine_id=None, ticket_id=tk, project_id=None, by=by)
        with pytest.raises(StoreNotFound):
            rounds.link_trend(s, section_id=sec, checkpoint_id="r1", machine_id=uuid.uuid4(), ticket_id=tk, project_id=None, by=by)
        with pytest.raises(StoreNotFound):
            rounds.link_trend(s, section_id=sec, checkpoint_id="r1", machine_id=None, ticket_id=uuid.uuid4(), project_id=None, by=by)
        with pytest.raises(StoreNotFound):
            rounds.link_trend(s, section_id=sec, checkpoint_id="r1", machine_id=None, ticket_id=None, project_id=uuid.uuid4(), by=by)
        rounds.link_trend(s, section_id=sec, checkpoint_id="r1", machine_id=m.id, ticket_id=tk, project_id=None, by=by)
    with b() as s:
        with pytest.raises(StoreNotFound):
            rounds.link_trend(s, section_id=sec, checkpoint_id="r1", machine_id=None, ticket_id=tk, project_id=None, by=(s.user_id, "B"))
