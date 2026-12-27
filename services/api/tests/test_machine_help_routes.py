"""Brief 344 routes without a database: what each one decides. The SQL, RLS and the two-people race run on Postgres in
tests/e2e/test_zz_fix_from_map.py. Synthetic data only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from store import access, fault_codes, fault_history, line_members, live, machine_help as repo, problem_reports, routing, tickets
from store import repairs
from v3_harness import USER_A, USER_B, install_fake_store, make_client, principal

from api.core.audit import NOT_AUDITED
from api.routes import machine_help

MID, LINE, PLANT, STOP = uuid4(), uuid4(), uuid4(), uuid4()


def now():
    return datetime.now(timezone.utc)


class World:
    def __init__(self, monkeypatch):
        install_fake_store(monkeypatch)
        self.claims, self.made, self.fixes, self.links = {}, [], [], []
        self.state, self.code, self.text = "faulted", "F-231", "Infeed jam at star wheel"
        self.candidates, self.reasons, self.stops, self.codes, self.reports = [], [], {}, [], []
        self.sop = self.listed = self.closed_by = self.existing = None
        world = self

        class Now:
            def __init__(self, s, machine_id, at):
                world_ = world
                self.machine = repo.Machine(machine_id, "Filler", LINE, PLANT)
                self.state, self.since = world_.state, at - timedelta(minutes=6)
                self.stopped = world_.state in machine_help.DOWN
                self.fault_code = world_.code if self.stopped else None
                self.reason_text = world_.text if self.stopped else None
                self.stop = repo.OpenStop(STOP, self.since, world_.code, world_.text) if self.stopped else None

        def ticket(tid=None, number=1001, status="new"):
            return repo.TicketRef(tid or uuid4(), number, status, None, "Ana")

        def put(s, m, user, name, at):
            world.claims[m.id] = repo.OnIt(m.id, user, name, at)
            return world.claims[m.id]

        def create(s, plant, **kw):
            world.made.append(kw)
            return {"id": uuid4(), "number": 1000 + len(world.made)}

        fakes = {
            repo: {
                "machine": lambda s, m: repo.Machine(m, "Filler", LINE, PLANT), "lock": lambda s, m: None,
                "on_it": lambda s, m: world.claims.get(m), "take": put,
                "on_it_for_line": lambda s, line: list(world.claims.values()),
                "release": lambda s, m: world.claims.pop(m, None),
                "stops_since": lambda s, ids, since: world.stops,
                "past_reasons": lambda s, m, exclude=None: world.reasons,
                "stock_of": lambda s, plant, parts: [repo.Stock(p, p, None, 2, "B3", now()) for p in parts],
                "approved_sop": lambda s, m, line, code: world.sop, "listed_fix": lambda s, m, code: world.listed,
                "is_lead": lambda s, plant, user: str(user) == "lead",
                "ticket_by_client": lambda s, m, c: None,
                "fix_of_stop": lambda s, m, stop: world.closed_by,
                "open_ticket": lambda s, m, **kw: ticket(world.existing) if world.existing else None,
                "stop_of": lambda s, m, stop: repo.OpenStop(stop, now(), world.code, world.text) if stop == STOP else None,
            },
            live: {"machine_states": lambda s, ids: {i: SimpleNamespace(state=world.state, since=now() - timedelta(minutes=6),
                                                                         last_seen=now()) for i in ids}},
            fault_history: {
                "subject_for_machine": lambda s, m: {"model": None},
                "candidates": lambda s, **kw: world.candidates,
                "record_fix": lambda s, tid, by, **kw: world.fixes.append((tid, kw)),
            },
            fault_codes: {"lookup": lambda s, m, code: world.codes},
            problem_reports: {"confirmed_knowledge": lambda s, **kw: world.reports},
            routing: {
                "config": lambda s, plant: {},
                "route": lambda cfg, **kw: {"team": {"name": "Controls"}, "person": (uuid4(), "Ravi")},
                "route_ticket": lambda s, tid, by: {"number": 1001, "team": "Controls",
                                                    "routing": {"target": [str(uuid4()), "Ravi"]}},
            },
            tickets: {
                "create": create,
                "add_link": lambda s, tid, by, **kw: world.links.append(kw),
                "set_status": lambda s, tid, by, to, **kw: {"number": 1001, "status": to},
                "get": lambda s, tid: {"number": 1001, "team": "Controls", "routing": None},
            },
            access: {"facts": lambda s: SimpleNamespace(
                department="maintenance", level="individual", persona=None, org_configured=True, admin=False,
                has_reports=False, contribution_off=False)},
            line_members: {"my_role": lambda s, line: None},
            repairs: {"answers_for": lambda s, refs: {},
                      "answer": lambda s, kind, tid, value, name: world.fixes.append((tid, {"lasting": value}))},
        }
        for module, things in fakes.items():
            for name, fn in things.items():
                monkeypatch.setattr(module, name, fn)
        monkeypatch.setattr(machine_help, "_Now", Now)
        self.client, self.who = make_client(machine_help.router)

    def help(self):
        r = self.client.get(f"/machines/{MID}/help")
        assert r.status_code == 200, r.text
        return r.json()

    def post(self, path, **body):
        return self.client.post(f"/machines/{MID}/{path}", json=body)


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def candidate(what, days, code="F-231", parts=("BRG-6204",)):
    return {"id": uuid4(), "ticket_id": uuid4(), "machine_id": MID, "model": None, "fault_code": code, "alarm_text": None,
            "cause": "", "fix_text": what, "parts": list(parts), "minutes": 10, "fixed_by_name": "Ana",
            "fixed_at": now() - timedelta(days=days), "number": 1000 + days, "title": "t"}


def test_nothing_on_record_says_so_and_offers_the_right_team(world):
    got = world.help()
    assert got["history"] == [] and got["parts"] == [] and got["first_step"] is None and got["manual"] is None
    assert got["ask"] == {"team": "Controls", "person": "Ravi"}


def test_earlier_fixes_with_how_often_the_part_and_where_it_is(world):
    world.candidates = [candidate("Changed the bearing", 9), candidate("Changed the bearing", 2)]
    world.reasons = [
        repo.GivenReason(uuid4(), now() - timedelta(days=1), "F-231", None, "Jam at infeed", "guide loose"),
        repo.GivenReason(uuid4(), now() - timedelta(days=1), "F-999", None, "Another fault", None),
    ]
    got = world.help()
    assert [(h["what"], h["source"], h["times"]) for h in got["history"]] == [
        ("Jam at infeed: guide loose", "stop_reason", 1), ("Changed the bearing", "ticket", 2)]
    assert got["history"][1]["ticket_number"] == 1002
    assert [(p["catalog_number"], p["on_hand"], p["bin"]) for p in got["parts"]] == [("BRG-6204", 2, "B3")]
    assert got["ask"] is None


def test_a_stop_without_a_code_matches_by_its_words(world):
    world.code = None
    world.reasons = [repo.GivenReason(uuid4(), now(), None, "Infeed jam at star wheel!", "Cleared jam", None)]
    assert [h["what"] for h in world.help()["history"]] == ["Cleared jam"]
    world.text = None
    assert world.help()["history"] == []


def page(remedy=None, document=None):
    return SimpleNamespace(source_document_id=document, page=12, document_filename="Sample manual.pdf", remedy=remedy)


def test_the_first_step_comes_from_the_most_trusted_approved_source_and_names_it(world):
    world.reports = [SimpleNamespace(match="machine_and_fault_code", permanent_fixes=["Tighten the guide"])]
    assert world.help()["first_step"]["source"] == "problem_report"
    world.listed = ("Check the starwheel", "Sample fault list")
    assert world.help()["first_step"] == {"text": "Check the starwheel", "source": "fault_list",
                                          "name": "Sample fault list", "page": None, "href": None}
    document = uuid4()
    world.codes = [page("Reset the drive", document)]
    got = world.help()
    assert (got["first_step"]["source"], got["first_step"]["page"]) == ("manual", 12)
    assert got["first_step"]["href"] == got["manual"]["href"] == f"/machines/{MID}/manuals?doc={document}&page=12"
    sop_id = uuid4()
    world.sop = repo.ApprovedSop(sop_id, "Clearing the infeed", "Stop the infeed", now())
    assert world.help()["first_step"] == {"text": "Stop the infeed", "source": "sop", "name": "Clearing the infeed",
                                          "page": None, "href": f"/sops/{sop_id}"}


def test_a_running_machine_has_no_card_content(world):
    world.state = "running"
    got = world.help()
    assert got["stopped"] is False and got["history"] == [] and got["ask"] is None and got["since"] is None


def test_on_it_once_then_somebody_else_is_told_who(world):
    assert world.post("on-it", your_name="Ana").json()["on_it"]["user_name"] == "Ana"
    assert world.post("on-it", your_name="Ana").status_code == 200
    world.who.current = principal(user=USER_B)
    taken = world.post("on-it", your_name="Ben")
    assert taken.status_code == 409 and "Ana is already on it" in taken.text
    assert world.client.get(f"/lines/{LINE}/on-it").json()["claims"][0]["mine"] is False


def test_a_tap_older_than_half_a_day_or_from_before_a_restart_is_not_written(world):
    old = (now() - timedelta(hours=13)).isoformat()
    assert world.post("on-it", your_name="Ana", at=old).json() == {"on_it": None, "ran_again": True}
    world.state = "running"
    late = (now() - timedelta(minutes=8)).isoformat()
    assert world.post("on-it", your_name="Ana", at=late).json()["ran_again"] is True
    assert world.claims == {}


def test_release_is_for_the_person_or_a_lead_and_running_again_releases(world):
    world.post("on-it", your_name="Ana")
    world.who.current = principal(user=USER_B)
    assert world.post("on-it/release").status_code in (403, 422)
    assert world.post("on-it/release", at=None).status_code == 403
    world.who.current = principal(user=USER_A)
    assert world.client.post(f"/machines/{MID}/on-it/release", json={}).status_code == 204
    assert world.claims == {}
    assert world.client.post(f"/machines/{MID}/on-it/release", json={}).status_code == 204
    world.claims[MID] = repo.OnIt(MID, UUID(USER_A), "Ana", now() - timedelta(minutes=30))
    world.state = "running"
    assert world.client.get(f"/lines/{LINE}/on-it").json()["claims"] == []


def test_closing_makes_one_ticket_with_its_fix_and_lets_go(world):
    world.post("on-it", your_name="Ana")
    got = world.post("fix", client_id="client-0001", your_name="Ana", stop_id=str(STOP), cause="Seized",
                     fix_text="Changed it", parts=["BRG-6204"])
    assert got.status_code == 200, got.text
    assert world.made[0]["source"] == {"kind": "stop", "id": str(STOP), "client_id": "client-0001"}
    assert world.fixes[0][1]["parts"] == ["BRG-6204"]
    assert world.links[0]["target"] == "alarm" and world.links[0]["label"] == world.text
    assert world.claims == {}


def test_lasting_or_temporary_is_one_tap_and_left_out_says_nothing(world):
    body = {"your_name": "Ana", "stop_id": str(STOP), "fix_text": "Cable tie"}
    assert world.post("fix", client_id="client-0007", **body).status_code == 200
    assert [kw for _, kw in world.fixes if "lasting" in kw] == []                  # not tapped: nothing is recorded
    assert world.post("fix", client_id="client-0008", lasting="temporary", **body).status_code == 200
    assert [kw for _, kw in world.fixes if "lasting" in kw] == [{"lasting": "temporary"}]
    assert world.post("fix", client_id="client-0009", lasting="forever", **body).status_code == 422


def test_closing_is_refused_without_words_for_a_foreign_stop_or_after_somebody_else(world):
    base = {"client_id": "client-0002", "your_name": "Ben"}
    assert world.post("fix", **base).status_code == 422
    assert world.post("fix", **base, fix_text="x", stop_id=str(uuid4())).status_code == 404
    world.closed_by = (1007, "Ana")
    refused = world.post("fix", **base, fix_text="x", stop_id=str(STOP))
    assert refused.status_code == 409 and "Ana already closed this stop (ticket #1007)" in refused.text
    assert world.made == []


def test_ask_routes_a_new_ticket_and_reuses_an_open_one(world):
    got = world.post("ask", client_id="client-0003", your_name="Ana").json()
    assert (got["team"], got["person"]) == ("Controls", "Ravi") and world.made[0]["priority"] == "high"
    world.existing = uuid4()
    again = world.post("ask", client_id="client-0004", your_name="Ana").json()
    assert again["ticket_id"] == str(world.existing) and len(world.made) == 1


def test_on_it_leaves_no_row_in_the_audit_log(world):
    paths = {r.path for r in machine_help.router.routes}
    assert NOT_AUDITED <= paths and all("on-it" in p for p in NOT_AUDITED)
