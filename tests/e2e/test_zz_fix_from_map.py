"""E2E (brief 344): fix it from the map, on a real Postgres with RLS.

A plantsim fault lands in the stop log; a person takes it, closes it with the cause and the part, and the next stop with
that fault shows the fix, the part, where it is, and what to do first. Also: two people take the same stop at the same
moment, the machine restarts while somebody types, and entries sent after no signal. Synthetic data only.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_zz_fix_from_map.py
"""
from __future__ import annotations

import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "plantsim" / "src"))
pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")

SCOPES = frozenset({"plant:read", "plant:write"})


@pytest.fixture(scope="module")
def engine():
    from v1_support import migrated_engine

    eng = migrated_engine()
    yield eng
    eng.dispose()


class World:
    """One invented company: a plant, a line with two fillers, three people, and a client that can be any of them."""

    def __init__(self, engine, monkeypatch):
        from plantsim import LineSpec, simulate
        from v1_support import make_tenant, seed_plant
        from v3_harness import make_client, principal

        from api.routes import machine_help

        self.engine, self._principal = engine, principal
        monkeypatch.setattr("api.db.get_engine", lambda: engine)
        self.tenant, self.ana = make_tenant(engine, f"Sample Juice {uuid.uuid4().hex[:6]}")
        self.plant, self.line, self.filler = seed_plant(engine, self.tenant, machine="Filler")
        self.line, self.filler = str(self.line), str(self.filler)
        with engine.begin() as c:
            self.ben, self.lee = str(uuid.uuid4()), str(uuid.uuid4())
            for uid in (self.ben, self.lee):
                c.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
                c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                          {"t": self.tenant, "u": uid})
        self.client, self.who = make_client(machine_help.router)
        truth = simulate(LineSpec(seed=7))
        self.faults = [seg for seg in truth.segments if seg.state == "faulted" and seg.reason_code]
        assert self.faults, "the simulated shift has a fault"

    def as_(self, user):
        self.who.current = self._principal(tenant=self.tenant, user=user, scopes=SCOPES)
        return self.client

    def sql(self, statement, **params):
        with self.engine.begin() as c:
            got = c.execute(text(statement), {"t": self.tenant, "m": self.filler, "l": self.line, **params})
            return got.fetchall() if got.returns_rows else None

    def stop(self, fault, *, minutes_ago=6, ended=None):
        """The simulated fault, as the ingest stores a stop, with the machine's live state."""
        start = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
        sid = str(uuid.uuid4())
        self.sql("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                 "reason_code, reason_text, live_state, is_open, source) values (:i, :t, :l, :m, :k, :a, :b, :c, :x, 'faulted', :o, 'opcua')",
                 i=sid, k=sid, a=start, b=ended or start, c=fault.reason_code, x=fault.reason_text, o=ended is None)
        self.live("faulted" if ended is None else "running", ended or start, fault if ended is None else None)
        return sid

    def live(self, state, since, fault=None):
        self.sql("delete from live_source where machine_id = :m")
        self.sql("insert into live_source (id, tenant_id, machine_id, kind, state, state_since, state_reason_code, "
                 "state_reason_text, last_seen) values (gen_random_uuid(), :t, :m, 'opcua', :s, :a, :c, :x, now())",
                 s=state, a=since, c=fault.reason_code if fault else None, x=fault.reason_text if fault else None)

    def restart(self, stop_id, *, minutes_ago):
        end = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
        self.sql("update downtime_event set is_open = false, ended_at = :b where id = :i", i=stop_id, b=end)
        self.live("running", end)

    def help(self, user):
        r = self.as_(user).get(f"/machines/{self.filler}/help")
        assert r.status_code == 200, r.text
        return r.json()

    def take(self, user, name, **body):
        return self.as_(user).post(f"/machines/{self.filler}/on-it", json={"your_name": name, **body})

    def fix(self, user, name, **body):
        body.setdefault("client_id", uuid.uuid4().hex)
        return self.as_(user).post(f"/machines/{self.filler}/fix", json={"your_name": name, **body})


@pytest.fixture
def world(engine, monkeypatch):
    return World(engine, monkeypatch)


def test_a_plantsim_fault_is_fixed_and_the_next_stop_shows_the_fix(world):
    fault = world.faults[0]
    world.sql("insert into machine_record_fault_code (id, tenant_id, machine_id, code, meaning, usual_fix, source) "
              "values (gen_random_uuid(), :t, :m, :c, 'Sample fault', 'Check the infeed guide.', 'Sample OEM manual p. 4')",
              c=fault.reason_code)
    world.sql("insert into spare_stock (id, tenant_id, plant_id, raw_catalog_number, catalog_number, on_hand, bin) "
              "values (gen_random_uuid(), :t, :p, 'BRG-6204', 'BRG-6204', 2, 'Cage B3')", p=world.plant)

    first = world.stop(fault, minutes_ago=45)
    before = world.help(world.ana)
    assert before["stopped"] and before["stop_id"] == first and before["fault_code"] == fault.reason_code
    assert before["history"] == [] and before["parts"] == []
    assert before["ask"]["team"], "nothing on record: the right team is offered"
    assert before["first_step"] == {"text": "Check the infeed guide.", "source": "fault_list",
                                    "name": "Sample OEM manual p. 4", "page": None, "href": None}

    assert world.take(world.ana, "Ana").status_code == 200
    entry = uuid.uuid4().hex
    saved = world.fix(world.ana, "Ana", client_id=entry, stop_id=first, cause="Bearing seized",
                      fix_text="Changed the starwheel bearing", parts=["2x BRG-6204"])
    assert saved.status_code == 200, saved.text
    again = world.fix(world.ana, "Ana", client_id=entry, stop_id=first, cause="Bearing seized",
                      fix_text="Changed the starwheel bearing", parts=["2x BRG-6204"])
    assert again.json() == saved.json(), "sent twice after no signal, stored once"
    assert world.sql("select count(*) from ticket where tenant_id = :t")[0][0] == 1
    assert world.help(world.ana)["on_it"] is None, "closing it lets go"
    assert world.sql("select on_hand from spare_stock where tenant_id = :t")[0][0] == 2, "no stock count is changed"

    world.restart(first, minutes_ago=30)
    world.stop(fault, minutes_ago=2)
    after = world.help(world.ben)
    assert [(h["what"], h["times"], h["source"]) for h in after["history"]] == [("Changed the starwheel bearing", 1, "ticket")]
    assert after["history"][0]["ticket_number"] == saved.json()["ticket_number"]
    assert [(p["catalog_number"], p["on_hand"], p["bin"]) for p in after["parts"]] == [("BRG-6204", 2, "Cage B3")]
    assert after["ask"] is None


def test_two_people_take_the_same_stop_at_the_same_moment(world):
    world.stop(world.faults[0])
    from v3_harness import make_client, principal

    from api.routes import machine_help

    def tap(who):
        client, holder = make_client(machine_help.router)
        holder.current = principal(tenant=world.tenant, user=who[0], scopes=SCOPES)
        return client.post(f"/machines/{world.filler}/on-it", json={"your_name": who[1]})

    for _ in range(5):
        world.sql("delete from machine_on_it where tenant_id = :t")
        with ThreadPoolExecutor(2) as pool:
            got = list(pool.map(tap, [(world.ana, "Ana"), (world.ben, "Ben")]))
        assert sorted(r.status_code for r in got) == [200, 409], [r.text for r in got]
        winner = next(r for r in got if r.status_code == 200).json()["on_it"]["user_name"]
        assert winner in next(r for r in got if r.status_code == 409).text
        line = world.as_(world.lee).get(f"/lines/{world.line}/on-it").json()["claims"]
        assert [c["user_name"] for c in line] == [winner]


def test_release_by_the_person_or_a_lead_and_by_running_again(world):
    stop = world.stop(world.faults[0], minutes_ago=30)
    assert world.take(world.ana, "Ana").status_code == 200
    release = f"/machines/{world.filler}/on-it/release"
    assert world.as_(world.ben).post(release, json={}).status_code == 403, "not theirs and not a lead"
    assert world.help(world.ana)["can_release"] is True and world.help(world.ben)["can_release"] is False
    world.sql("insert into team (id, tenant_id, plant_id, name, lead_id, position) "
              "values (gen_random_uuid(), :t, :p, 'Sample shift', :u, 9)", p=world.plant, u=world.lee)
    assert world.help(world.lee)["can_release"] is True
    assert world.as_(world.lee).post(release, json={}).status_code == 204
    assert world.help(world.ana)["on_it"] is None

    assert world.take(world.ana, "Ana").status_code == 200
    world.sql("update machine_on_it set taken_at = now() - interval '20 minutes' where tenant_id = :t")
    world.restart(stop, minutes_ago=4)
    assert world.help(world.ben)["on_it"]["user_name"] == "Ana", "running 4 minutes: still theirs"
    world.restart(stop, minutes_ago=6)
    assert world.as_(world.ben).get(f"/lines/{world.line}/on-it").json()["claims"] == []
    assert world.sql("select count(*) from machine_on_it where tenant_id = :t")[0][0] == 0, "no history is kept"


def test_the_machine_restarts_while_somebody_types_and_the_words_are_kept(world):
    fault = world.faults[0]
    stop = world.stop(fault)
    assert world.help(world.ana)["stop_id"] == stop           # the form opens on this stop
    world.restart(stop, minutes_ago=0)
    saved = world.fix(world.ana, "Ana", stop_id=stop, fix_text="Cleared the jam")
    assert saved.status_code == 200, saved.text
    code, alarm = world.sql("select fault_code, alarm_text from fault_fix where tenant_id = :t")[0]
    assert (code, alarm) == (fault.reason_code, fault.reason_text)
    late = world.fix(world.ben, "Ben", stop_id=stop, fix_text="Something else")
    assert late.status_code == 409 and "Ana already closed this stop" in late.text


def test_a_tap_sent_after_no_signal(world):
    stop = world.stop(world.faults[0], minutes_ago=40)
    world.restart(stop, minutes_ago=20)
    tapped = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    got = world.take(world.ana, "Ana", at=tapped)
    assert got.json() == {"on_it": None, "ran_again": True}
    world.stop(world.faults[0], minutes_ago=5)
    held = world.take(world.ben, "Ben")
    assert held.json()["on_it"]["user_name"] == "Ben"
    # Ana's release from before Ben's tap arrives late: Ben keeps it, even though a lead or Ana could release.
    assert world.as_(world.ben).post(f"/machines/{world.filler}/on-it/release", json={"at": tapped}).status_code == 204
    assert world.help(world.ben)["on_it"]["mine"] is True


def test_ask_reaches_the_right_team_once_and_closing_uses_the_same_ticket(world):
    stop = world.stop(world.faults[0])
    body = {"client_id": uuid.uuid4().hex, "your_name": "Ana"}
    asked = world.as_(world.ana).post(f"/machines/{world.filler}/ask", json=body)
    assert asked.status_code == 200, asked.text
    assert asked.json()["team"]
    assert world.as_(world.ana).post(f"/machines/{world.filler}/ask", json=body).json()["ticket_id"] == asked.json()["ticket_id"]
    saved = world.fix(world.ben, "Ben", stop_id=stop, fix_text="Reset the guide rail")
    assert saved.json()["ticket_id"] == asked.json()["ticket_id"]
    assert world.sql("select count(*) from ticket where tenant_id = :t")[0][0] == 1


def test_another_company_sees_nothing(world, engine):
    from v1_support import make_tenant

    world.stop(world.faults[0])
    assert world.take(world.ana, "Ana").status_code == 200
    other_tenant, other_user = make_tenant(engine, "Other company")
    world.who.current = world._principal(tenant=other_tenant, user=other_user, scopes=SCOPES)
    assert world.client.get(f"/machines/{world.filler}/help").status_code == 404
    assert world.client.get(f"/lines/{world.line}/on-it").json()["claims"] == []
    assert world.client.post(f"/machines/{world.filler}/on-it", json={"your_name": "X"}).status_code == 404
