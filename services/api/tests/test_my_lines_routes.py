"""Brief 233 routes: a line owner with 0, 1 and 3 lines. The database is faked; the rules are real."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N
from uuid import UUID

import pytest
from store.my_lines import LineFacts, LineRef, TicketRow
from v3_harness import make_client, principal

from api.routes import my_lines as routes

NOW = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)
L1, L2, L3 = (str(UUID(int=i)) for i in (1, 2, 3))
NAMES = {L1: "Filler 1", L2: "Packaging 2", L3: "Press 3"}
OWNS = {"none": [], "one": [L1], "three": [L1, L2, L3]}
USERS = {k: str(UUID(int=100 + i)) for i, k in enumerate(OWNS)}


def _facts(line: LineRef) -> LineFacts:
    f = LineFacts(line_id=line.id, name=line.name, plant_id="p1", plant_name="Akron")
    if line.id == L2:                                       # this one has data, an overdue ticket and stops to tag
        f.ever, f.stops_waiting = True, 4
        f.tickets = [TicketRow("t1", 1001, "Fix guard", "todo", NOW.date() - timedelta(days=1), NOW.date()),
                     TicketRow("t2", 1002, "Seal", "verified", None, NOW.date())]
    return f


class Source:
    def __init__(self, user: str, opted: set[str]):
        self.user, self.opted = user, opted

    def _ref(self, i: str) -> LineRef:
        return LineRef(i, NAMES[i], "p1", "Akron")

    def owned(self, user_id):
        who = next(k for k, v in USERS.items() if v == user_id)
        return [self._ref(i) for i in OWNS[who]]

    def line(self, line_id):
        return self._ref(line_id) if line_id in NAMES else None

    def facts(self, line, now):
        return _facts(line)

    def people(self, line_id):
        return [{"user_id": "u", "name": "Casey", "title": "Line lead", "department": "Production", "tie": "owner"}]

    def handover(self, line_id, now):
        return {"report": None, "notes": []}

    def week(self, line, now):
        return {"changeovers": 2, "rounds_late": 1, "rounds_skipped": 0}

    def weekly_on(self):
        return self.user in self.opted

    def set_weekly(self, on):
        (self.opted.add if on else self.opted.discard)(self.user)


@pytest.fixture
def call(monkeypatch):
    opted: set[str] = set()

    @contextmanager
    def source(p):
        yield Source(str(p.user_id), opted)

    monkeypatch.setattr(routes, "_source", source)
    client, current = make_client(routes.router)
    client.app.dependency_overrides[routes.get_now] = lambda: NOW

    def _call(who, method, path, **kw):
        current.current = principal(user=USERS[who])
        return client.request(method, path, **kw)

    return _call


@pytest.mark.parametrize("who,names", [("none", []), ("one", ["Filler 1"]),
                                       ("three", ["Packaging 2", "Filler 1", "Press 3"])])
def test_one_card_per_owned_line_needs_me_most_first(call, who, names):
    body = call(who, "GET", "/my-lines").json()
    assert [c["name"] for c in body["lines"]] == names
    assert "points" in body["rule"] and body["weekly_summary"] is False


def test_a_line_without_data_says_what_to_connect(call):
    card = call("one", "GET", "/my-lines").json()["lines"][0]
    assert card["has_data"] is False and card["downtime"] is None
    assert card["connect"]["href"] == f"/lines/{L1}/data"


def test_owner_tab_has_the_card_people_handover_and_wins(call):
    body = call("three", "GET", f"/my-lines/{L2}").json()
    assert body["card"]["overdue_tickets"]["count"] == 1 and body["card"]["stops_waiting"] == 4
    assert body["people"][0]["tie"] == "owner"
    assert [w["title"] for w in body["wins"]] == ["Ticket #1002 Seal"]
    assert body["week"]["rounds_late"] == 1
    assert call("three", "GET", f"/my-lines/{UUID(int=9)}").status_code == 404


def test_weekly_summary_is_off_until_asked_and_per_person(call):
    assert call("one", "PUT", "/my-lines/weekly-summary", json={"enabled": True}).json() == {"enabled": True}
    assert call("one", "GET", "/my-lines").json()["weekly_summary"] is True
    assert call("three", "GET", "/my-lines").json()["weekly_summary"] is False
