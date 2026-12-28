"""Pilot command center routes and rules (brief 306) over a fake store: access, risks and their boundaries, the go /
no-go checklist and the weekly note. The sample pilot on a real Postgres is in tests/e2e/test_pilot_command.py.
No database, no network, no AI. All data is synthetic.
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from downtime_fake import line_stops
from api.core.errors import install_error_handlers
from api.routes import pilot_command as pc
from store import pilot_command as st
from v3_harness import principal

START = date(2027, 1, 4)
END = START + timedelta(days=34)
NOW = datetime(2027, 1, 31, 12, 0, tzinfo=timezone.utc)
ADMIN = principal(scopes=frozenset({"admin", "plant:read"}))
PLANT_USER = principal(scopes=frozenset({"plant:read", "plant:write"}))


def at(day: int, hour: int = 10) -> datetime:
    return datetime.combine(START + timedelta(days=day - 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=hour)


def pilot(status: str = "active") -> st.PilotRef:
    return st.PilotRef(plan_id=uuid.UUID(int=1), tenant_id=uuid.UUID(int=2), tenant="Sample Foods",
                       plant_id=uuid.UUID(int=3), plant="Plant North", line_id=uuid.UUID(int=4), line="Filler line 3",
                       start=START, end=END, status=status)


def stops(before: int = 30, during: int = 45) -> list[st.StopRec]:
    days = [(d, before) for d in range(-29, 1, 2)] + [(d, during) for d in range(1, 28, 2)]
    return [st.StopRec(ref=f"s{i}", start=at(d), end=at(d) + timedelta(minutes=m), machine_id="m1", reason=f"F{i % 3}",
                       planned=False) for i, (d, m) in enumerate(days)]


class FakeStore:
    """The store module's functions over plain values a test can change."""

    def __init__(self):
        self.pilot = pilot()
        self.data = st.DataRec(connections=[("on", NOW - timedelta(minutes=5))], live_sources=0, live_seen=None,
                               collectors=1, heartbeat=NOW, guard_fires=0, last_guard_at=None)
        self.roles = [st.GroupActivity("operator", 3, 2, NOW - timedelta(days=1), at(-2))]
        self.teams = [st.GroupActivity("Maintenance", 2, 1, NOW - timedelta(days=1), None)]
        self.done = st.WorkRec(captures=4, tickets_closed=2, cmms_closed=1, handovers_signed=5)
        self.weeks = [START + timedelta(weeks=i) for i in range(4)]
        self.base = st.BaselineRec(values={"since": str(START - timedelta(days=30)),
                                           "until": str(START - timedelta(days=1)),
                                           "captured_at": str(START - timedelta(days=1))}, locked_by=uuid.UUID(int=9))
        self.events = stops(45, 30)
        self.crit = [st.CriterionRec("mttr_repeat_faults", 20, 25, True)]
        self.sup = st.SupportRec(open_tickets=2, urgent_tickets=0, overdue_tickets=0,
                                 requests=[(at(8), at(8, 14), "fixed")])

    def list_pilots(self, s, *, after=None, limit=50):
        return [] if after else [self.pilot]

    def get_pilot(self, s, plan_id):
        return self.pilot if plan_id == self.pilot.plan_id else None

    def data_health(self, s, p, *, since):
        return self.data

    def role_activity(self, s, p, *, recent, until):
        return self.roles

    def team_activity(self, s, p, *, recent, until):
        return self.teams

    def work(self, s, p, *, since, until):
        return self.done

    def review_weeks(self, s, p, *, since):
        return self.weeks

    def baseline(self, s, p):
        return self.base

    def records(self, s, p, *, since, until):
        return line_stops(self.stops(s, p, since=since, until=until))

    def stops(self, s, p, *, since, until):
        return [x for x in self.events if since <= x.start < until]

    def criteria(self, s, p):
        return self.crit

    def support(self, s, p, *, today):
        return self.sup


@pytest.fixture
def fake(monkeypatch):
    store = FakeStore()

    @contextmanager
    def session():
        yield object()

    monkeypatch.setattr(pc, "_store", lambda: store)
    monkeypatch.setattr(pc, "admin_session", session)
    return store


def client(who=ADMIN, now=NOW) -> TestClient:
    app = FastAPI()
    install_error_handlers(app)
    for route in pc.router.routes:
        for dep in route.dependant.dependencies:
            if dep.name == "principal":
                app.dependency_overrides[dep.call] = lambda: who
    app.dependency_overrides[pc.get_command_now] = lambda: now
    app.include_router(pc.router)
    return TestClient(app)


URL = f"/admin/pilot-command/{uuid.UUID(int=1)}"


def page(**kw):
    r = client(**kw).get(URL)
    assert r.status_code == 200, r.text
    return r.json()


def rules_of(body) -> list[str]:
    return [r["rule"] for r in body["risks"]]


def checks_of(body) -> dict[str, str]:
    return {c["key"]: c["state"] for c in body["checklist"]}


def test_staff_only(fake):
    for path in ("/admin/pilot-command", URL, URL + "/note"):
        assert client(who=PLANT_USER).get(path).status_code == 403


def test_a_healthy_pilot_is_green_and_go(fake):
    body = page()
    assert (body["status"], body["risks"], body["decision"]) == ("green", [], "go")
    assert (body["week"], body["weeks_total"]) == (4, 5)
    assert body["data"]["state"] == "ok"
    assert body["adoption"]["roles"] == [{"name": "Operators", "people": 3, "active": 2, "last_active_on": "2027-01-30"}]
    assert body["adoption"]["reviews_held"] == 3 and body["adoption"]["full_weeks"] == 3
    value = body["value"]
    assert value["baseline_locked"] and value["confidence"] in ("moderate", "low") and value["recovered_minutes"] > 0
    kpis = {k["key"]: k for k in value["kpis"]}
    assert kpis["mttr"]["direction"] == "better" and kpis["mttr"]["baseline"] == 45 and kpis["mttr"]["now"] == 30
    assert value["criteria"][0]["looks_met"] is True
    assert body["support"]["median_first_reply_hours"] == 4.0


@pytest.mark.parametrize(("seen", "state", "risk"), [
    (NOW - timedelta(hours=3, minutes=59), "ok", False),
    (NOW - timedelta(hours=4), "stale", True),
    (None, "stale", True),
])
def test_no_data_for_four_hours(fake, seen, state, risk):
    fake.data = st.DataRec([("on", seen)], 0, None, 1, NOW, 0, None)
    body = page()
    assert body["data"]["state"] == state
    assert ("no_data" in rules_of(body)) is risk


def test_nothing_connected_is_said_plainly(fake):
    fake.data = st.DataRec([("off", NOW)], 0, None, 0, None, 0, None)
    body = page()
    assert body["data"]["state"] == "none"
    assert body["risks"][0]["message"].startswith("Nothing is connected")
    assert body["status"] == "red" and body["risks"][0]["href"] == "/admin/health"


def test_missing_review_and_quiet_role(fake):
    fake.weeks = [START]
    fake.roles = [st.GroupActivity("maintenance", 2, 0, NOW - timedelta(days=5, minutes=1), at(-2)),
                  st.GroupActivity("engineer", 1, 1, NOW - timedelta(days=4, hours=23), at(-2)),
                  st.GroupActivity("viewer", 1, 0, None, NOW - timedelta(days=2))]      # added two days ago: not judged
    body = page()
    assert rules_of(body) == ["no_weekly_review", "role_inactive"]
    assert body["status"] == "amber" and body["risks"][1]["message"].startswith("Maintenance:")
    assert all(r["href"] == f"/admin/pilots/{uuid.UUID(int=1)}" for r in body["risks"])
    assert checks_of(body)["reviews"] == "no_go" and checks_of(body)["adoption"] == "no_go"
    assert body["decision"] == "no_go"


def test_kpi_trending_the_wrong_way_and_the_value_check(fake):
    fake.events = stops(30, 45)
    body = page()
    worse = [r for r in body["risks"] if r["rule"] == "kpi_worse"]
    assert any(r["message"].startswith("Mean time to repair is worse than the baseline by 50%") for r in worse)
    assert body["value"]["recovered_minutes"] < 0 and checks_of(body)["value"] == "no_go"


def test_no_baseline_means_no_figure(fake):
    fake.base = None
    body = page()
    assert (body["value"]["baseline_locked"], body["value"]["confidence"]) == (False, "none")
    assert body["value"]["recovered_minutes"] is None
    assert checks_of(body)["value"] == "unknown" and body["decision"] == "not_yet"


def test_a_baseline_captured_after_go_live_is_not_locked(fake):
    fake.base = st.BaselineRec(values={**fake.base.values, "captured_at": str(START + timedelta(days=3))}, locked_by=None)
    value = page()["value"]
    assert not value["baseline_locked"] and value["recovered_minutes"] is None and value["confidence"] == "none"


def test_a_finished_pilot_has_no_risks_to_act_on(fake):
    fake.pilot = pilot("ended")
    fake.data = st.DataRec([], 0, None, 0, None, 0, None)
    body = page()
    assert body["ended"] and body["risks"] == [] and checks_of(body)["data"] == "no_go"


def test_unanswered_request_blocks_go(fake):
    fake.sup = st.SupportRec(1, 0, 0, [(NOW - timedelta(hours=30), None, "new")])
    body = page()
    assert body["support"]["oldest_unanswered_hours"] == 30.0 and checks_of(body)["support"] == "no_go"


def test_the_note_states_facts_only(fake):
    fake.weeks = []
    note = client().get(URL + "/note").json()
    text = note["text"]
    assert note["subject"] == "Plant North · Filler line 3: pilot week 4 of 5"
    assert note["sent_by_racklore"] is False and "No AI" in note["written_by"]
    for said in ("Operators: 2 of 3 active", "4 floor captures, 3 work orders closed, 5 handovers signed",
                 "Weekly review not held yet", "Confidence:", "Hold this week's review together."):
        assert said in text
    assert "Sample Foods" not in text                     # the sponsor's own company name is not needed
    for never in ("compatible", "safe to install"):
        assert never not in text.lower()


def test_list_404_and_bad_cursor(fake):
    body = client().get("/admin/pilot-command").json()
    assert body["next_cursor"] is None
    assert [(i["plant"], i["status"], i["decision"]) for i in body["items"]] == [("Plant North", "green", "go")]
    assert client().get(f"/admin/pilot-command/{uuid.uuid4()}").status_code == 404
    assert client().get("/admin/pilot-command?cursor=nope").status_code == 422
