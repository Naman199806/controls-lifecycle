"""Contribution routes (brief 229) over an in-memory source: the switch, who sees what, the same page for everyone,
audit entries, and no way to order people by a number. Synthetic data; the org is ``store.org_fake.FakeOrg``."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest
from store.org_fake import FakeOrg
from v3_harness import make_client, principal

from api.routes import contribution as C

BOSS, MGR, LEAD, TECH, PEER, ADMIN = ("u-sam.reyes", "u-maint.akron", "u-sup.filler", "u-tech.one", "u-qual.akron",
                                      "u-dana.ortiz")


class Fake:
    def __init__(self):
        self.org, self.state, self.saved, self.log = FakeOrg(), "chain", {}, []
        self.me = None

    def mode(self):
        return self.state

    def set_mode(self, mode):
        self.state = mode
        return mode

    def is_admin(self):
        return self.me == ADMIN

    def facts(self, person):
        return {k: [] for k in ("projects", "tickets", "ideas", "eng_changes", "ppap", "fixes", "crew", "goals")}

    def lines(self):
        return {}

    def production(self, start, end):
        return [], []

    def quality(self, line_id, end, now):
        return None

    def notes(self, person, period):
        return {side: {"text": text, "author": who, "updated_at": None}
                for (p, q, side), (text, who) in self.saved.items() if (p, q) == (person, period)}

    def save_note(self, person, period, side, text, author):
        self.saved[(person, period, side)] = (text, author)

    def audit(self, action, person, period, **detail):
        self.log.append(NS(user_id=self.me, action=action, target=person, at=datetime.now(timezone.utc),
                           detail={"period": period, **detail}))

    def access_log(self, person):
        return [r for r in reversed(self.log) if r.target == person]


@pytest.fixture()
def app():
    client, who = make_client(C.router)
    fake = Fake()

    @contextmanager
    def source(p):
        fake.me = str(p.user_id)
        yield fake

    client.app.dependency_overrides[C.get_source_factory] = lambda: source

    def as_(user):
        who.current = principal(user=user)
        return client

    return NS(as_=as_, fake=fake)


def url(person, tail=""):
    return f"/contribution/people/{person}{tail}?period=2026-Q4"


def test_off_until_an_admin_turns_it_on(app):
    app.fake.state = "off"
    r = app.as_(TECH).get(url(TECH))
    assert r.status_code == 403 and r.json()["error"]["code"] == "CONTRIBUTION_OFF"
    assert app.as_(MGR).get("/contribution/team").status_code == 403
    assert app.as_(MGR).put("/contribution/settings", json={"mode": "chain"}).status_code == 403
    assert app.as_(ADMIN).put("/contribution/settings", json={"mode": "chain"}).json()["mode"] == "chain"
    assert app.as_(TECH).get(url(TECH)).status_code == 200


def test_person_chain_and_admin_see_it_and_nobody_else(app):
    for viewer in (TECH, MGR, BOSS, ADMIN):
        assert app.as_(viewer).get(url(TECH)).status_code == 200, viewer
    for viewer in (PEER, LEAD, "u-tech.two"):
        assert app.as_(viewer).get(url(TECH)).status_code == 404, viewer
        assert app.as_(viewer).get(url(TECH, "/one-pager.pdf")).status_code == 404
        assert app.as_(viewer).get(url(TECH, "/access")).status_code == 404
    assert app.as_(ADMIN).get(url("u-nobody")).status_code == 404


def test_direct_reports_mode_is_the_person_and_their_manager_only(app):
    app.fake.state = "direct_reports"
    assert app.as_(TECH).get(url(TECH)).status_code == 200
    assert app.as_(MGR).get(url(TECH)).status_code == 200
    assert app.as_(BOSS).get(url(TECH)).status_code == 404
    assert app.as_(ADMIN).get(url(TECH)).status_code == 404
    ids = [p["id"] for p in app.as_(BOSS).get("/contribution/team?scope=all").json()["people"]]
    assert MGR in ids and TECH not in ids


def test_the_person_sees_exactly_what_their_manager_sees(app):
    app.as_(MGR).put(f"/contribution/people/{TECH}/note", json={"period": "2026-Q4", "text": "Good capper work"})
    app.as_(TECH).put(f"/contribution/people/{TECH}/note", json={"period": "2026-Q4", "text": "Ask me about PMs"})
    mine, theirs = app.as_(TECH).get(url(TECH)).json(), app.as_(MGR).get(url(TECH)).json()
    assert mine.pop("may") == {"write_person_note": True, "write_manager_note": False}
    assert theirs.pop("may") == {"write_person_note": False, "write_manager_note": True}
    assert mine == theirs
    assert mine["notes"]["manager"]["text"] == "Good capper work"
    assert mine["notes"]["person"]["text"] == "Ask me about PMs"


def test_an_admin_outside_the_chain_reads_but_does_not_write_the_managers_note(app):
    app.fake.is_admin = lambda: app.fake.me == PEER
    app.fake.org.sees_all = lambda u: u == PEER
    app.fake.org.can_see = lambda v, p: v == PEER or FakeOrg.can_see(app.fake.org, v, p)
    got = app.as_(PEER).get(url(TECH))
    assert got.status_code == 200 and got.json()["may"]["write_manager_note"] is False
    r = app.as_(PEER).put(f"/contribution/people/{TECH}/note", json={"period": "2026-Q4", "text": "x"})
    assert r.status_code == 403


def test_every_view_and_export_is_audited_and_the_person_sees_who(app):
    app.as_(MGR).get(url(TECH))
    app.as_(MGR).get(url(TECH) + "&view=one_pager")
    pdf = app.as_(MGR).get(url(TECH, "/one-pager.pdf"))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert [r.action for r in app.fake.log] == ["contribution.record.viewed", "contribution.one_pager.viewed",
                                                "contribution.one_pager.exported"]
    items = app.as_(TECH).get(f"/contribution/people/{TECH}/access").json()["items"]
    assert items[0] == {**items[0], "who": "Morgan Diaz", "action": "exported", "period": "2026-Q4"}


def test_team_collect_is_by_name_and_audits_each_person(app):
    got = app.as_(MGR).get("/contribution/team").json()
    names = [p["name"] for p in got["people"]]
    assert names == sorted(names, key=str.casefold) and got["total"] == len(names) >= 3
    r = app.as_(MGR).get("/contribution/team/one-pagers?period=2026-Q4&format=zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    exported = [x.target for x in app.fake.log if x.action == "contribution.one_pager.exported"]
    assert exported == [p["id"] for p in got["people"]]


@pytest.mark.parametrize("query", ["sort=verified_minutes", "sort=goals_met", "sort=score", "sort_by=tickets",
                                   "order=desc", "sort=name&top=5"])
def test_sorting_by_any_number_is_refused(app, query):
    for path in ("/contribution/team", "/contribution/team/one-pagers"):
        r = app.as_(MGR).get(f"{path}?{query}")
        assert r.status_code == 400 and r.json()["error"]["code"] == "CONTRIBUTION_SORT_NOT_ALLOWED", path


def test_api_keys_are_refused(app):
    from api.core.auth import Principal

    client = app.as_(MGR)
    who = principal(user=MGR)
    service = Principal(kind="service", user_id=None, tenant_id=who.tenant_id, scopes=who.scopes)
    for dep in list(client.app.dependency_overrides):
        if dep is not C.get_source_factory:
            client.app.dependency_overrides[dep] = lambda: service
    assert client.get(url(TECH)).status_code == 403
