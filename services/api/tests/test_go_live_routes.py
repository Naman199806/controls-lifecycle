"""Go-live routes (brief 207): the facts, the simulated rehearsal report and the admin pilot-health view.
In-memory source: no database, no network, no LLM. The SQL itself is exercised by tests/e2e/test_go_live.py on Postgres."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from api.routes import go_live as routes
from v3_harness import TENANT_A, make_client, principal

NOW = datetime(2027, 1, 12, 9, 0, tzinfo=timezone.utc)
PLANT = uuid4()
READER = principal(scopes=frozenset({"plant:read"}))
WRITER = principal(scopes=frozenset({"plant:read", "plant:write"}))
ADMIN = principal(scopes=frozenset({"admin"}))


def facts(**over) -> routes.GoLiveFacts:
    base = dict(plant_id=str(PLANT), plant_name="Plant 1", line_id=None, shift_count=0, lines_total=0, lines_set_up=0, class_a_total=0,
                class_a_ready=0, teams_total=0, class_a_with_owner=0, connections_mapped=0, signals_mapped=0, signals_live=0,
                shifts_with_data=0, first_downtime_minutes=None, tickets_routed=0, tickets_accepted=0, book_owner_set=False,
                book_bottleneck_set=False, book_has_fault_codes_or_docs=False, people_invited=0, roles_in_use=0, data_simulated=False)
    return routes.GoLiveFacts(**{**base, **over})


def report(plant: UUID = PLANT, **over) -> dict:
    checks = [{"name": "Every mapped tag sent a value", "ok": True, "detail": "11 of 11"},
              {"name": "Downtime minutes match", "ok": False, "detail": "73 found, 74 simulated"}]
    base = dict(label="SIMULATED TEST: a simulated shift, not validation on a real plant", simulated=True, generated_at="2027-01-12T06:00:00+00:00",
                plant_id=str(plant), stations=[{"name": "Filler", "tags": 5, "ok": True, "detail": "5 of 5"}], checks=checks, passed=1, total=2,
                shift={"hours": 8, "stops": 9, "downtime_minutes": 74, "good_count": 46210})
    return {**base, **over}


class FakeSource:
    def __init__(self) -> None:
        self.plants: dict[UUID, routes.GoLiveFacts] = {}
        self.saved: list[dict] = []
        self.pilot_rows: list[routes.PilotHealthRow] = []

    def facts(self, s, tenant_id, plant_id, user_id):
        return self.plants.get(plant_id)

    def setup(self, s, tenant_id, plant_id):
        return routes.RehearsalSetup(plant_id=str(plant_id), plant_name="Plant 1", stations=[]) if plant_id in self.plants else None

    def latest_rehearsal(self, s, tenant_id, plant_id):
        return self.saved[-1] if self.saved else None

    def save_rehearsal(self, s, tenant_id, plant_id, user_id, rep, passed, total):
        self.saved.append(rep)

    def pilots(self, s, now):
        return self.pilot_rows


@pytest.fixture
def env(monkeypatch):
    src = FakeSource()
    src.plants[PLANT] = facts()

    @contextmanager
    def session(*a, **k):
        yield object()

    monkeypatch.setattr(routes, "_source", lambda: src)
    monkeypatch.setattr(routes, "tenant_db", session)
    monkeypatch.setattr(routes, "admin_session", session)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_now] = lambda: NOW
    who.current = READER
    return c, who, src


def row(plant: str, days, **kw) -> routes.PilotHealthRow:
    why = routes.quiet_reason(days, 10)
    base = dict(plan_id=str(uuid4()), tenant="T", plant=plant, line="L", days_since_data=days, open_tickets=0, people_active_week=0, oee_pct=None,
                downtime_minutes_week=None, shifts_with_data=0, quiet=why is not None, quiet_reason=why, simulated=False)
    return routes.PilotHealthRow(**{**base, **kw})


# ---- the pure rules ---------------------------------------------------------------------------------------------

def test_quiet_rule_is_two_days_without_data_or_none_ever_after_day_one():
    assert routes.quiet_reason(0, 10) is None and routes.quiet_reason(1, 10) is None
    assert routes.quiet_reason(2, 10) == "No data for 2 days"
    assert routes.quiet_reason(None, 0) is None
    assert routes.quiet_reason(None, 3) == "No data has ever arrived"


def test_a_shift_is_the_day_split_by_the_shift_pattern():
    assert routes.shift_seconds(3) == 8 * 3600 and routes.shift_seconds(2) == 12 * 3600 and routes.shift_seconds(0) == 8 * 3600


def test_simulated_and_sample_names_are_recognised():
    for label in ("Plantsim OPC UA", "Plant in a box", "simulated line", "Sample plant"):
        assert routes.looks_simulated(label), label
    assert not routes.looks_simulated("Filler PLC (192.168.1.10)")


# ---- facts ------------------------------------------------------------------------------------------------------

def test_facts_for_a_plant(env):
    c, _, src = env
    src.plants[PLANT] = facts(class_a_total=4, class_a_ready=3, data_simulated=True)
    r = c.get(f"/go-live/plants/{PLANT}/facts")
    assert r.status_code == 200, r.text
    assert r.json()["class_a_ready"] == 3 and r.json()["data_simulated"] is True


def test_unknown_plant_is_404_and_a_bad_id_is_422(env):
    c, _, _ = env
    assert c.get(f"/go-live/plants/{uuid4()}/facts").status_code == 404
    assert c.get("/go-live/plants/not-a-uuid/facts").status_code == 422
    assert c.get(f"/go-live/plants/{uuid4()}/rehearsal-setup").status_code == 404


def test_reading_needs_plant_read(env):
    c, who, _ = env
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/go-live/plants/{PLANT}/facts").status_code == 403


# ---- rehearsal --------------------------------------------------------------------------------------------------

def test_no_rehearsal_yet_is_null_and_the_newest_wins(env):
    c, who, src = env
    assert c.get(f"/go-live/plants/{PLANT}/rehearsal").json() == {"report": None}
    who.current = WRITER
    assert c.post(f"/go-live/plants/{PLANT}/rehearsal", json=report()).status_code == 201
    second = report(generated_at="2027-01-13T06:00:00+00:00")
    assert c.post(f"/go-live/plants/{PLANT}/rehearsal", json=second).status_code == 201
    got = c.get(f"/go-live/plants/{PLANT}/rehearsal").json()["report"]
    assert got["generated_at"] == "2027-01-13T06:00:00+00:00" and got["simulated"] is True


def test_a_report_that_is_not_marked_simulated_is_refused(env):
    c, who, src = env
    who.current = WRITER
    for bad in (report(simulated=False), report(label="Validation on the real plant")):
        assert c.post(f"/go-live/plants/{PLANT}/rehearsal", json=bad).status_code == 422
    assert src.saved == []


def test_counts_and_plant_must_match_the_report(env):
    c, who, src = env
    who.current = WRITER
    assert c.post(f"/go-live/plants/{PLANT}/rehearsal", json=report(passed=2)).status_code == 422
    assert c.post(f"/go-live/plants/{PLANT}/rehearsal", json=report(plant=uuid4())).status_code == 422
    assert c.post(f"/go-live/plants/{uuid4()}/rehearsal", json=report()).status_code == 422   # report names another plant
    assert src.saved == []


def test_storing_a_report_needs_plant_write(env):
    c, _, src = env
    assert c.post(f"/go-live/plants/{PLANT}/rehearsal", json=report()).status_code == 403
    assert src.saved == []


# ---- pilot health -----------------------------------------------------------------------------------------------

def test_pilot_health_is_admin_only(env):
    c, who, _ = env
    for p in (READER, WRITER):
        who.current = p
        assert c.get("/admin/pilot-health").status_code == 403


def test_quiet_pilots_come_first_then_the_longest_silence(env):
    c, who, src = env
    who.current = ADMIN
    src.pilot_rows = [row("B", 0), row("C", 3), row("A", 9), row("D", 1)]
    r = c.get("/admin/pilot-health")
    assert r.status_code == 200, r.text
    assert [p["plant"] for p in r.json()["pilots"]] == ["A", "C", "D", "B"]
    assert r.json()["pilots"][0]["quiet"] is True and r.json()["pilots"][3]["quiet"] is False
    assert r.json()["generated_at"].startswith("2027-01-12T09:00:00")
