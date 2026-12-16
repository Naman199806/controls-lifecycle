"""Brief 226 routes: who gets what, over the contract fake. The database is faked; the rules are real."""
from __future__ import annotations

import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pytest
from store.errors import StoreInvalidTransition
from store.manager_views import OneOnOne
from v3_harness import make_client, principal

from api.routes import my_team as routes

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packages" / "rules" / "tests"))
from my_team_fake import TODAY, FakeReader  # noqa: E402


class Source:
    def __init__(self, notes, opted):
        self.reader, self.notes, self.opted = FakeReader(), notes, opted
        self.me = None

    def plant_names(self):
        return {"P1": "Akron"}

    def note(self, leader, report):
        return self.notes.get((leader, report), OneOnOne(leader, report))

    def save_notes(self, leader, report, text, seen):
        if self.note(leader, report).updated_at != seen:
            raise StoreInvalidTransition("changed")
        self.notes[leader, report] = OneOnOne(leader, report, text, datetime.now(timezone.utc))
        return self.notes[leader, report]

    def mark_met(self, leader, report):
        self.notes[leader, report] = OneOnOne(leader, report, self.note(leader, report).notes,
                                              last_met_at=datetime(2026, 12, 15, tzinfo=timezone.utc))
        return self.notes[leader, report]

    def weekly_note_on(self):
        return self.me in self.opted

    def set_weekly_note(self, on):
        (self.opted.add if on else self.opted.discard)(self.me)


@pytest.fixture
def call(monkeypatch):
    notes, opted = {}, set()

    @contextmanager
    def source(p):
        src = Source(notes, opted)
        src.me = str(p.user_id)
        yield src

    monkeypatch.setattr(routes, "_source", source)
    monkeypatch.setattr(routes, "_today", lambda: TODAY)
    client, current = make_client(routes.router)

    def _call(who, method, path, **kw):
        current.current = principal(user=who)
        return client.request(method, path, **kw)

    return _call


def test_team_direct_and_everyone_under_me(call):
    direct = call("plant", "GET", "/my-team").json()
    assert [x["name"] for x in direct["rows"]] == ["Mia", "Quinn"]
    everyone = call("plant", "GET", "/my-team?scope=all").json()
    assert everyone["total"] == 6 and everyone["plants"] == [{"id": "P1", "name": "Akron"}]
    assert [x["name"] for x in call("plant", "GET", "/my-team?manager_id=mia").json()["rows"]] == ["Ana", "Leo"]


def test_peers_and_people_above_get_404(call):
    for who, person in (("leo", "ana"), ("leo", "mia"), ("mia", "quinn")):
        assert call(who, "GET", f"/my-team/one-on-one/{person}").status_code == 404
        assert call(who, "PUT", f"/my-team/one-on-one/{person}/notes", json={"notes": "x"}).status_code == 404
        assert call(who, "POST", f"/my-team/one-on-one/{person}/met").status_code == 404
        assert call(who, "GET", f"/my-team?manager_id={person}").status_code == 404


def test_dotted_line_owner_gets_the_slice_only(call):
    team = call("pat", "GET", "/my-team").json()
    assert team["rows"] == [] and [d["name"] for d in team["dotted"]] == ["Tom"]
    assert [p["id"] for p in call("pat", "GET", "/my-team/projects").json()["projects"]] == ["pr-tom-l9"]
    assert call("pat", "GET", "/my-team/one-on-one/tom").status_code == 404


def test_rollup_projects_department_and_plant(call):
    roll = call("plant", "GET", "/my-team/rollup").json()
    assert {d["name"] for d in roll["departments"]} == {"Maintenance", "Quality"} and roll["slips"]
    assert call("mia", "GET", "/my-team/projects").json()["projects"]
    dept = call("plant", "GET", "/my-team/departments/d-maintenance")
    assert dept.status_code == 200 and dept.json()["people_count"] == 4, dept.text
    assert call("quinn", "GET", "/my-team/departments/d-maintenance").status_code == 403
    assert call("plant", "GET", "/my-team/departments/d-nope").status_code == 404
    plant = call("plant", "GET", "/my-team/departments")
    assert plant.status_code == 200 and plant.json()["plant_name"] == "Akron", plant.text
    assert call("mia", "GET", "/my-team/departments?plant_id=P1").status_code == 403


def test_both_people_see_and_edit_the_shared_notes(call):
    first = call("mia", "PUT", "/my-team/one-on-one/leo/notes", json={"notes": "Talk about spares"})
    assert first.status_code == 200, first.text
    mine = {x["leader_id"]: x for x in call("leo", "GET", "/my-team/shared-notes").json()["items"]}
    assert mine["mia"]["notes"] == "Talk about spares"
    assert "plant" in mine                                        # my manager's manager, with nothing written yet
    stale = call("leo", "PUT", "/my-team/shared-notes/mia", json={"notes": "overwrite"})
    assert stale.status_code == 409
    ok = call("leo", "PUT", "/my-team/shared-notes/mia",
              json={"notes": "Talk about spares and PM", "updated_at": mine["mia"]["updated_at"]})
    assert ok.status_code == 200, ok.text
    assert call("mia", "GET", "/my-team/one-on-one/leo").json()["shared"]["notes"] == "Talk about spares and PM"
    assert call("leo", "PUT", "/my-team/shared-notes/quinn", json={"notes": "x"}).status_code == 404


def test_met_moves_changed_since_and_weekly_note_opt_in(call):
    assert call("mia", "POST", "/my-team/one-on-one/leo/met").status_code == 200
    assert call("mia", "GET", "/my-team/one-on-one/leo").json()["since"] == "2026-12-15"
    assert call("mia", "GET", "/my-team").json()["weekly_note"] is False
    assert call("mia", "PUT", "/my-team/weekly-note", json={"enabled": True}).json() == {"enabled": True}
    assert call("mia", "GET", "/my-team").json()["weekly_note"] is True
