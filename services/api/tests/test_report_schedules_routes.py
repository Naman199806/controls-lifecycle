"""Brief 244 routes: subscribe, pause, preview as yourself, the send log and its retry, admin defaults. The database is
faked (an in-memory source with the same methods); the rules and packs are real."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time, timezone
from types import SimpleNamespace as N
from uuid import UUID, uuid4

import pytest
from reports import packs
from store import report_schedules as rs
from store.errors import StoreNotFound
from store.org_fake import FakeOrg
from v3_harness import make_client, principal

from api.routes import report_schedules as routes

NOW = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
ORG = FakeOrg()
LINES = [("line-a1", ["u-sup.filler"]), ("line-a2", ["u-sup.pack"]), ("line-d1", ["u-sup.extr"])]
PEOPLE = [f"u-{s}" for s in ("sup.filler", "sup.pack", "sup.extr", "op.one")]
USERS = {"lead": "u-sup.filler", "other": "u-sup.pack", "admin": "u-dana.ortiz", "newbie": "u-nobody"}
CLOSED = {"u-nobody": {"department_weekly": "none", "plant_monthly": "read-only"}}


class State:
    def __init__(self):
        self.subs: dict[str, rs.Subscription] = {}
        self.sends: list[rs.Send] = []
        self.defaults: dict[UUID, rs.Default] = {}


class Source:
    def __init__(self, user: str, st: State):
        self.user, self.st = user, st

    def access(self):
        out = {k: "open" for k in packs.PACKS}
        out.update(CLOSED.get(self.user, {}))
        return out

    def is_admin(self): return self.user == "u-dana.ortiz"
    def tz(self): return "America/Chicago"
    def channels(self): return {"email": True, "teams": False, "slack": False}
    def departments(self): return ["production", "maintenance"]
    def subscriptions(self): return [s for s in self.st.subs.values() if str(s.user_id) == self.user]

    def subscribe(self, i):
        i = rs.check_subscription(i)
        s = rs.Subscription(uuid4(), self.user, i.pack_key, i.channel, i.weekday, i.month_day, i.send_at, i.tz, "active", "self")
        self.st.subs[f"{self.user}:{i.pack_key}:{i.channel}"] = s
        return s

    def set_status(self, sid, status):
        for k, s in self.st.subs.items():
            if s.id == sid and str(s.user_id) == self.user:
                self.st.subs[k] = rs.Subscription(**{**s.__dict__, "status": status})
                return self.st.subs[k]
        raise StoreNotFound("subscription not found")

    def sends(self, everyone): return [s for s in self.st.sends if everyone or str(s.user_id) == self.user]

    def retry(self, sid):
        for i, s in enumerate(self.st.sends):
            if s.id == sid and (str(s.user_id) == self.user or self.is_admin()):
                if s.status != "failed":
                    raise rs.StoreInvalidInput("only a failed send can be retried")
                self.st.sends[i] = rs.Send(**{**s.__dict__, "status": "pending", "error": None, "attempts": 0})
                return self.st.sends[i]
        raise StoreNotFound("send not found")

    def defaults(self): return list(self.st.defaults.values())

    def set_default(self, role, i):
        if not self.is_admin():
            raise rs.require_admin.__globals__["TenantForbidden"]("Only owners and admins can set default report subscriptions")
        i = rs.check_subscription(i)
        d = rs.Default(uuid4(), role, i.pack_key, i.channel, i.weekday, i.month_day, i.send_at)
        self.st.defaults[d.id] = d
        return d

    def delete_default(self, did): self.st.defaults.pop(did)

    def build(self, pack_key, now):
        cards = [dict(line_id=lid, name=f"Name {lid}", plant_id="p", plant_name="Akron", has_data=True, connect=None, owner=None,
                      oee={"value": 70.6, "goal": 85.0, "below": True},
                      downtime={"today": 1, "week": 412.4, "normal_day": 1, "week_normal": 300.0, "today_over": False, "week_over": True},
                      biggest_loss=None, stops_waiting=2, overdue_tickets={"count": 0, "items": []},
                      projects_at_risk={"count": 0, "items": []}, changes_waiting={"count": 0, "items": []}, score=1, why=[])
                 for lid, _ in LINES]
        scope = packs.scope_for(ORG, self.user, lines=LINES, people=PEOPLE)
        return packs.build_pack(pack_key, cards, scope=scope, recipient={"user_id": self.user, "name": "Me"},
                                period=packs.period_for(pack_key, now.date()), now=now)


@pytest.fixture
def call(monkeypatch):
    st = State()

    @contextmanager
    def source(p):
        yield Source(str(p.user_id), st)

    monkeypatch.setattr(routes, "_source", source)
    client, current = make_client(routes.router)
    client.app.dependency_overrides[routes.get_now] = lambda: NOW

    def _call(who, method, path, **kw):
        current.current = principal(user=USERS[who])
        return client.request(method, path, **kw)

    _call.state = st
    return _call


def test_lists_the_four_packs_with_what_you_may_subscribe_to(call):
    body = call("newbie", "GET", "/report-schedules").json()
    by = {p["key"]: p for p in body["packs"]}
    assert set(by) == set(packs.PACKS)
    assert by["department_weekly"]["allowed"] is False and "department" in by["department_weekly"]["why"]
    assert by["plant_monthly"]["allowed"] is True and by["plant_monthly"]["cadence"] == "monthly"
    assert body["channels"] == {"email": True, "teams": False, "slack": False} and body["tz"] == "America/Chicago"


def test_subscribe_picks_day_time_zone_and_channel_and_can_be_changed(call):
    r = call("lead", "PUT", "/report-schedules/subscriptions",
             json={"pack_key": "line_owner_weekly", "channel": "email", "weekday": 3, "time": "06:30", "tz": "Europe/Berlin"})
    assert r.status_code == 200
    s = r.json()
    assert (s["weekday"], s["time"], s["tz"], s["status"]) == (3, "06:30", "Europe/Berlin", "active")
    assert s["next_text"] == "Every Thursday at 06:30 (Europe/Berlin)"
    mine = call("lead", "GET", "/report-schedules").json()["subscriptions"]
    assert [x["pack_key"] for x in mine] == ["line_owner_weekly"]
    assert call("other", "GET", "/report-schedules").json()["subscriptions"] == []          # one person's list is theirs


def test_a_monthly_pack_takes_a_day_of_the_month(call):
    s = call("admin", "PUT", "/report-schedules/subscriptions",
             json={"pack_key": "plant_monthly", "channel": "slack", "month_day": 2, "time": "08:00", "tz": "UTC"}).json()
    assert s["month_day"] == 2 and s["weekday"] is None and s["next_text"] == "Day 2 of each month at 08:00 (UTC)"


@pytest.mark.parametrize("body", [{"pack_key": "nope"}, {"pack_key": "line_owner_weekly", "channel": "sms"},
                                  {"pack_key": "line_owner_weekly", "time": "25:00"},
                                  {"pack_key": "plant_monthly", "month_day": 31},
                                  {"pack_key": "line_owner_weekly", "tz": "Mars/Base"}])
def test_bad_input_is_a_clean_4xx(call, body):
    assert 400 <= call("lead", "PUT", "/report-schedules/subscriptions", json=body).status_code < 500


def test_you_cannot_subscribe_to_a_pack_your_role_does_not_open(call):
    r = call("newbie", "PUT", "/report-schedules/subscriptions", json={"pack_key": "department_weekly"})
    assert r.status_code == 403
    assert call("newbie", "GET", "/report-schedules/preview?pack=department_weekly").status_code == 403


def test_pause_resume_and_unsubscribe_one_of_your_own(call):
    sid = call("lead", "PUT", "/report-schedules/subscriptions", json={"pack_key": "line_owner_weekly"}).json()["id"]
    for status in ("paused", "active", "unsubscribed"):
        assert call("lead", "POST", f"/report-schedules/subscriptions/{sid}", json={"status": status}).json()["status"] == status
    assert call("other", "POST", f"/report-schedules/subscriptions/{sid}", json={"status": "paused"}).status_code == 404


def test_preview_is_the_pack_as_you_would_get_it_and_never_holds_another_line(call):
    body = call("lead", "GET", "/report-schedules/preview?pack=line_owner_weekly").json()
    lines, people = packs.pack_ids(body)
    assert lines == {"line-a1"} and body["recipient"]["user_id"] == "u-sup.filler"
    assert body["sections"][0]["rows"][0]["cells"][0]["display"] == "71%"
    other = call("other", "GET", "/report-schedules/preview?pack=line_owner_weekly").json()
    assert packs.pack_ids(other)[0] == {"line-a2"}


def test_preview_as_pdf(call):
    r = call("lead", "GET", "/report-schedules/preview?pack=line_owner_weekly&format=pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert "line-owner-weekly-2026-W51.pdf" in r.headers["content-disposition"]


def test_send_log_is_yours_and_admins_may_see_everyones_and_retry_a_failed_one(call):
    st = call.state
    mk = lambda user, status: rs.Send(uuid4(), user, "line_owner_weekly", "email", "2026-W51", status, 2, "SMTP: down" if status == "failed" else None,
                                      "Line owner weekly: Dec 14 to Dec 20", None, NOW, None)
    failed = mk("u-sup.filler", "failed")
    st.sends += [failed, mk("u-sup.pack", "sent")]
    mine = call("lead", "GET", "/report-schedules/sends").json()["sends"]
    assert [x["status"] for x in mine] == ["failed"] and mine[0]["error"] == "SMTP: down"
    assert call("lead", "GET", "/report-schedules/sends?everyone=true").status_code == 403
    assert len(call("admin", "GET", "/report-schedules/sends?everyone=true").json()["sends"]) == 2
    again = call("lead", "POST", f"/report-schedules/sends/{failed.id}/retry").json()
    assert again["status"] == "pending" and again["error"] is None
    assert call("lead", "POST", f"/report-schedules/sends/{failed.id}/retry").status_code == 422      # no longer failed
    assert call("other", "POST", f"/report-schedules/sends/{uuid4()}/retry").status_code == 404


def test_admins_set_and_remove_defaults_per_role_and_others_cannot(call):
    body = {"role_key": "production", "pack_key": "line_owner_weekly", "channel": "email", "weekday": 0, "time": "07:00"}
    assert call("lead", "PUT", "/report-schedules/defaults", json=body).status_code == 403
    d = call("admin", "PUT", "/report-schedules/defaults", json=body).json()
    assert d["role_key"] == "production" and d["pack_key"] == "line_owner_weekly"
    assert [x["id"] for x in call("lead", "GET", "/report-schedules/defaults").json()["defaults"]] == [d["id"]]
    assert call("admin", "DELETE", f"/report-schedules/defaults/{d['id']}").status_code == 204
    assert call("admin", "GET", "/report-schedules/defaults").json()["defaults"] == []
