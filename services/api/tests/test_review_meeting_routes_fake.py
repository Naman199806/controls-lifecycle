"""Brief 241 without a database: the meeting routes over a stand-in store, with the real agenda, action and summary
rules."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import date, datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import v3_harness
from store import tickets

from api.routes import weekly_review_meeting as routes

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
MEETING, PLANT, LINE, PERSON = (str(uuid4()) for _ in range(4))


class Forbidden(Exception):
    pass


class Meetings:
    """What the routes ask of store.weekly_review, kept in memory."""

    MeetingForbidden = Forbidden

    def __init__(self):
        self.meeting = None
        self.items, self.actions, self.sent, self.owner_only = [], [], [], False

    def scope_of(self, s, kind, ref, plant_id=None):
        return SimpleNamespace(kind=kind, ref=ref, line_ids=[uuid4()], plant_id=PLANT)

    def line_ref(self, s, line_id):
        return SimpleNamespace(tz="UTC")

    def get_snapshot(self, s, line_id, monday):
        return {"report": {"kpis": [{"key": "oee", "value": 0.6, "vs_last_points": -4.0}],
                           "losses": {"items": [{"key": "jam", "label": "Jams", "minutes": 40, "stops": 3}]}}}

    def plant_goal_targets(self, s, plant_id):
        return {"oee": 0.7}

    def scope_projects(self, s, scope):
        return []

    def open_actions(self, s, scope, monday):
        return []

    def overdue_tickets(self, s, scope, today):
        return []

    def book_waiting(self, s, scope):
        return []

    def find_meeting(self, s, scope, monday):
        return self.meeting

    def create_meeting(self, s, scope, monday, items, *, by, by_name):
        self.items = [{**i, "id": str(uuid4()), "spent_seconds": 0, "notes": "", "hidden": False,
                       "added_by_owner": False} for i in items]
        self.meeting = {"id": MEETING, "plant_id": PLANT, "scope_kind": scope.kind, "scope_ref": LINE,
                        "scope_name": "Juice line", "week_start": monday, "status": "open",
                        "attendees": [], "started_at": None, "closed_at": None, "summary_sent_at": None,
                        "created_by": None, "created_by_name": by_name}
        return self.meeting, True

    def get_meeting(self, s, meeting_id):
        return self.meeting

    def set_attendance(self, s, meeting_id, people):
        self.meeting["attendees"] = people

    def start_meeting(self, s, meeting_id):
        self.meeting.update(status="running", started_at=NOW)
        return self.meeting

    def close_meeting(self, s, meeting_id):
        self.meeting.update(status="closed", closed_at=NOW)
        return self.meeting

    def list_items(self, s, meeting_id):
        return self.items

    def list_actions(self, s, meeting_id):
        return self.actions

    def carried_closed(self, s, meeting_id):
        return []

    def _guard(self):
        if self.owner_only:
            raise Forbidden("only the meeting's owner may do that")

    def add_item(self, s, meeting_id, title, *, planned_seconds):
        self._guard()
        self.items.append({"id": str(uuid4()), "position": len(self.items), "kind": "custom", "title": title,
                           "rule": "", "facts": [], "planned_seconds": planned_seconds, "spent_seconds": 0,
                           "notes": "", "hidden": False, "added_by_owner": True})
        return self.items[-1]

    def set_order(self, s, meeting_id, ids):
        self._guard()
        self.items.sort(key=lambda i: ids.index(i["id"]))
        return self.items

    def update_item(self, s, meeting_id, item_id, **changes):
        self._guard()
        item = next(i for i in self.items if i["id"] == str(item_id))
        item.update(changes)
        return item

    def add_action(self, s, meeting_id, *, kind, text, item_id, owner, due_on, ticket_id):
        self.actions.append({"id": str(uuid4()), "item_id": str(item_id) if item_id else None, "kind": kind,
                             "text": text, "owner_id": str(owner[0]) if owner else None,
                             "owner_name": owner[1] if owner else "", "due_on": due_on,
                             "ticket_id": str(ticket_id) if ticket_id else None, "ticket_number": None,
                             "outcome": "open", "outcome_reason": ""})
        return self.actions[-1]

    def close_action(self, s, action_id, meeting_id, outcome, reason):
        action = next(a for a in self.actions if a["id"] == str(action_id))
        action.update(outcome=outcome, outcome_reason=reason)
        return action

    def mark_summary_sent(self, s, meeting_id):
        if self.meeting["summary_sent_at"]:
            return False
        self.meeting["summary_sent_at"] = NOW
        return True

    def emit_summary(self, s, meeting, title, link, audience):
        self.sent.append((title, link, audience))


@pytest.fixture
def api(monkeypatch):
    client, who = v3_harness.make_client(routes.router)
    meetings = Meetings()
    monkeypatch.setattr(routes, "tenant_db", lambda principal: nullcontext(SimpleNamespace(user_id=who.current.user_id)))
    monkeypatch.setattr(routes, "_store", lambda: (None, meetings))
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    monkeypatch.setattr(tickets, "create", lambda s, plant_id, **kw: {"id": uuid4()})
    return client, meetings


def _open(client):
    r = client.post("/review-meetings", json={"scope_kind": "line", "scope_ref": LINE, "author_name": "Ana"})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_meeting_opens_once_with_the_rules_agenda_and_is_run(api):
    client, meetings = api
    first = _open(client)
    assert first["created"] and [i["kind"] for i in first["items"]] == ["kpis", "losses"]
    assert first["week_start"] == date(2026, 11, 30).isoformat() and _open(client)["created"] is False
    url = f"/review-meetings/{MEETING}"
    assert client.get(url).json()["scope_name"] == "Juice line"
    assert client.get("/review-meetings", params={"scope_kind": "line", "scope_ref": LINE}).status_code == 200
    there = client.put(f"{url}/attendance", json={"people": [{"id": PERSON, "name": "Ana"}]}).json()
    assert there["attendees"][0]["name"] == "Ana"
    assert client.post(f"{url}/start").json()["status"] == "running"

    item = client.post(f"{url}/items", json={"title": "Safety walk"}).json()
    order = client.put(f"{url}/order", json={"item_ids": [item["id"]]}).json()
    assert order[0]["title"] == "Safety walk"
    assert client.patch(f"{url}/items/{item['id']}", json={"notes": "done"}).json()["notes"] == "done"

    action = client.post(f"{url}/actions", json={"kind": "action", "text": "Change the belt", "item_id": item["id"],
                                                 "owner": {"name": "Ana"}, "due_on": "2026-12-16"})
    assert action.status_code == 200 and action.json()["ticket_id"], action.text
    assert client.post(f"{url}/actions", json={"kind": "action", "text": "No owner"}).status_code == 422
    carried = f"{url}/carried/{action.json()['id']}"
    assert client.post(carried, json={"outcome": "late"}).status_code == 422
    assert client.post(carried, json={"outcome": "done"}).json()["outcome"] == "done"


def test_only_the_owner_changes_the_agenda(api):
    client, meetings = api
    item = _open(client)["items"][0]
    meetings.owner_only = True
    url = f"/review-meetings/{MEETING}"
    assert client.post(f"{url}/items", json={"title": "x"}).status_code == 403
    assert client.put(f"{url}/order", json={"item_ids": []}).status_code == 403
    assert client.patch(f"{url}/items/{item['id']}", json={"hidden": True}).status_code == 403


def test_the_summary_is_sent_once_and_only_after_closing(api):
    client, meetings = api
    _open(client)
    url = f"/review-meetings/{MEETING}"
    client.put(f"{url}/attendance", json={"people": [{"id": PERSON, "name": "Ana"}]})
    assert client.post(f"{url}/summary/send").status_code == 409
    assert client.get(f"{url}/summary").json()["final"] is False
    client.post(f"{url}/close")
    assert client.post(f"{url}/summary/send").json()["sent"] is True
    assert client.post(f"{url}/summary/send").json()["sent"] is False
    (title, link, audience), = meetings.sent
    assert "Juice line" in title and link.startswith("/lines/") and [str(a) for a in audience] == [PERSON]


def test_no_meeting_yet_is_not_found(api):
    client, _ = api
    assert client.get("/review-meetings", params={"scope_kind": "line", "scope_ref": LINE}).status_code == 404
