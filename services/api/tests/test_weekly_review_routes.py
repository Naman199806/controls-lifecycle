"""Weekly line review route (brief 212). In-memory rows: no database, no network, no LLM. The SQL itself is exercised by
tests/e2e/test_weekly_review.py on Postgres."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.routes import weekly_review as routes
from rules import weekly_review as wr
from store.weekly_review import LineRef
from v3_harness import make_client, principal

UTC = timezone.utc
TZ = "America/Chicago"
LINE, PLANT = uuid4(), uuid4()
WEEK = wr.week_for_monday(date(2026, 12, 7), TZ)
NOW = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)          # Tuesday after the week
READER = principal(scopes=frozenset({"plant:read"}))


def run(day: int, scrap=50):
    t = WEEK.start + timedelta(days=day, hours=1)
    return SimpleNamespace(line_id=LINE, machine_id=None, shift="A", started_at=t, ended_at=t + timedelta(hours=8), good=900,
                           scrap=scrap, ideal_cycle_seconds=20.0, source_file="mes.csv", source_row=day + 1)


def event(minutes: float, reason="JAM"):
    t = WEEK.start + timedelta(hours=3)
    return SimpleNamespace(line_id=LINE, machine_id=None, started_at=t, ended_at=t + timedelta(minutes=minutes), planned=False,
                           reason_code=reason, reason_text=None, source_file="stops.csv", source_row=2)


def inputs(**over):
    base = {"line_id": str(LINE), "line_name": "Line 1", "tz": TZ, "sample": False, "runs": [run(d) for d in range(5)],
            "events": [event(30)], "fixes": [], "teams": [{"team": "Controls", "opened": 2, "closed": 1, "overdue": 1}],
            "projects": [{"id": "p1", "title": "New guard", "status": "in_progress", "due_date": date(2026, 12, 1), "owner": "Ana",
                          "last_update": None}], "book": [], "coverage": None, "badges": None}
    return {**base, **over}


class FakeSource:
    def __init__(self):
        self.snapshot = None
        self.inp = inputs()
        self.missing = False
        self.asked = []

    def load(self, principal, line_id, when, now):
        self.asked.append(when)
        if self.missing:
            return None
        line = LineRef(LINE, PLANT, "Line 1", TZ, False)
        latest = wr.snapshot_week(now, TZ)
        week = wr.week_of(when, TZ) if when else latest
        have = {week.monday} if self.snapshot else set()
        return {"line": line, "week": week, "latest": latest, "inputs": self.inp, "snapshot": self.snapshot, "have": have}


@pytest.fixture
def env(monkeypatch):
    src = FakeSource()
    monkeypatch.setattr(routes, "_source", lambda: src)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    c, who = make_client(routes.router)
    who.current = READER
    return c, src


def test_default_is_the_last_finished_week_live_when_not_frozen(env):
    c, src = env
    r = c.get(f"/lines/{LINE}/weekly-review")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["week"]["label"] == "2026-W50" and b["source"] == "live" and b["in_progress"] is False and b["frozen_at"] is None
    assert b["report"]["unplanned_minutes"] == 30 and b["changed"] == []
    assert len(b["weeks"]) == 12 and b["weeks"][0]["monday"] == "2026-12-07" and b["weeks"][0]["snapshot"] is False
    assert b["next_snapshot_at"] is not None and b["line_name"] == "Line 1"


def test_a_given_day_picks_its_week_and_an_unfinished_week_is_in_progress(env):
    c, src = env
    b = c.get(f"/lines/{LINE}/weekly-review?week=2026-12-16").json()
    assert b["week"]["monday"] == "2026-12-14" and b["in_progress"] is True


def test_report_has_the_review_sections(env):
    c, _ = env
    rep = c.get(f"/lines/{LINE}/weekly-review").json()["report"]
    assert [k["key"] for k in rep["kpis"]] == ["availability", "performance", "quality", "oee"]
    assert rep["losses"]["items"][0]["label"] == "JAM"
    assert rep["tickets"]["teams"] == [{"team": "Controls", "opened": 2, "closed": 1, "overdue": 1}]
    assert rep["projects"]["at_risk"][0]["reason"].startswith("Past its due date")
    assert rep["trust"]["coverage"]["state"] == "coming_soon" and rep["trust"]["badges"]["state"] == "coming_soon"
    assert all(k["source"]["href"].startswith("/lines/") for k in rep["kpis"])


def test_frozen_snapshot_is_shown_and_changes_are_listed(env):
    c, src = env
    frozen = wr.from_store(inputs(events=[event(10)]), WEEK, generated_at=NOW)
    src.snapshot = {"report": frozen, "frozen_at": datetime(2026, 12, 14, 12, 0, tzinfo=UTC)}
    b = c.get(f"/lines/{LINE}/weekly-review").json()
    assert b["source"] == "snapshot" and b["report"]["unplanned_minutes"] == 10      # the meeting sees the frozen numbers
    changed = {x["key"]: x for x in b["changed"]}
    assert changed["downtime.minutes"] == {"key": "downtime.minutes", "was": 10.0, "now": 30.0}
    assert b["weeks"][0]["snapshot"] is True and b["next_snapshot_at"] is None


def test_snapshot_without_changes_lists_none(env):
    c, src = env
    src.snapshot = {"report": wr.from_store(inputs(), WEEK, generated_at=NOW), "frozen_at": NOW}
    assert c.get(f"/lines/{LINE}/weekly-review").json()["changed"] == []


def test_sample_line_is_labelled_and_not_trusted(env):
    c, src = env
    src.inp = inputs(sample=True)
    rep = c.get(f"/lines/{LINE}/weekly-review").json()["report"]
    assert rep["sample"] is True and rep["trust"]["state"] == "not_yet_trusted"


def test_unknown_line_is_404(env):
    c, src = env
    src.missing = True
    assert c.get(f"/lines/{uuid4()}/weekly-review").status_code == 404


def test_bad_date_is_422(env):
    c, _ = env
    assert c.get(f"/lines/{LINE}/weekly-review?week=not-a-date").status_code == 422


def test_needs_the_read_scope():
    c, who = make_client(routes.router)
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/lines/{LINE}/weekly-review").status_code == 403


def unread(hour):
    a = WEEK.start + timedelta(hours=hour)
    return {"gaps": [{"start": a.isoformat(), "end": (a + timedelta(hours=1)).isoformat(), "reason": "the link dropped"}],
            "machines": ["Filler"]}


def test_a_week_with_unread_time_says_so_and_is_not_trusted(env):
    c, src = env
    assert "not_read" not in c.get(f"/lines/{LINE}/weekly-review").json()["report"]
    src.inp = inputs(not_read=unread(1))
    rep = c.get(f"/lines/{LINE}/weekly-review").json()["report"]
    assert rep["not_read"]["machines"] == ["Filler"] and rep["trust"]["state"] == "not_yet_trusted"
    assert wr.NOT_READ_REASON in rep["trust"]["reasons"]


def test_a_published_review_keeps_the_line_and_adds_what_became_known(env):
    c, src = env
    frozen = wr.from_store(inputs(not_read=unread(1)), WEEK, generated_at=NOW)
    src.snapshot = {"report": frozen, "frozen_at": NOW}
    src.inp = inputs()                                                 # nothing missing any more: the line stays
    rep = c.get(f"/lines/{LINE}/weekly-review").json()["report"]
    assert rep["not_read"] == unread(1) and rep["trust"]["reasons"].count(wr.NOT_READ_REASON) == 1
    src.inp = inputs(not_read=unread(5))
    assert len(c.get(f"/lines/{LINE}/weekly-review").json()["report"]["not_read"]["gaps"]) == 2
