"""E2E (brief 157): a plant manager asks what changed on the line this week, and why.

A Filler line on real Postgres: 4 baseline weeks of MES stops (Filler E-101 twice a week, Capper S-02 four times)
and this week (E-101 six times). The engineer J. Diaz imported a new Filler PLC program on Dec 3 that changed
rung 14 (brief 97's tables). A Capper work order recorded a part. The production runs carry a shift.

The real ``api.routes.what_changed`` reads it all through the store and the fixed rule says: downtime up 38%
(212 to 293 min), Filler E-101 tripled after a PLC change on Dec 3 (rung 14, by J. Diaz). The suggestion for the
inbox cites the same records; the AI wording, with no provider, stays the rule's text. Another company sees nothing.

Real Postgres via STORE_TEST_DATABASE_URL (skips otherwise). The router is mounted on a local app (the lead
registers it in api.main). Read-only toward the plant; no LLM, no network.
"""
from __future__ import annotations

import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
from cockpit_seed import make_people, migrated_engine  # noqa: E402

TODAY = date(2026, 12, 10)
WEEK = datetime(2026, 12, 4, tzinfo=timezone.utc)
BASE = datetime(2026, 11, 6, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})


@pytest.fixture(scope="module")
def engine():
    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    return make_people(engine)


@pytest.fixture
def api(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import what_changed

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(what_changed.router)
    c.app.dependency_overrides[what_changed.get_what_changed_today] = lambda: TODAY
    c.app.dependency_overrides[what_changed.get_card_llm] = lambda: None

    def as_(name: str):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=SCOPES)
        return c
    return as_


def seed(engine, people) -> dict[str, str]:
    from store import lines, machines, plants, tenant_session
    from store import line_members as members
    from store import plc_versions as pv

    tid, owner = people["owner"]
    _, eng = people["eng"]
    tag = uuid.uuid4().hex[:6]
    with tenant_session(engine, tid, owner) as s:
        plant = plants.create(s, f"Akron {tag}")
        line = lines.create(s, plant.id, f"Line 2 {tag}")
        filler = machines.create(s, line.id, "Filler", criticality=5)
        capper = machines.create(s, line.id, "Capper", criticality=3)
        members.add(s, line.id, uuid.UUID(eng), "engineer", "J. Diaz")
    with tenant_session(engine, tid, eng) as s:
        v1 = pv.record_version(s, filler.id, sha256="a" * 64, filename="Filler_v1.L5X",
                               imported_at=datetime(2026, 10, 1, tzinfo=timezone.utc)).version
        v2 = pv.record_version(s, filler.id, sha256="b" * 64, filename="Filler_v2.L5X",
                               imported_at=datetime(2026, 12, 3, 15, tzinfo=timezone.utc)).version
        ch = pv.save_change(s, v1.id, v2.id, {"counts": {"rungs_changed": 1}, "rungs": [
            {"program": "MainProgram", "routine": "Faults", "kind": "rung", "change": "changed", "before_number": 14,
             "after_number": 14, "noise": False, "citation": "MainProgram/Faults rung 14"}]})
    with engine.begin() as conn:
        def stop(machine_id, code, at, minutes, k):
            conn.execute(text(
                "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                "reason_code, reason_text, planned) values (:t, :l, :m, :k, :a, :b, :c, 'Fault', false)"),
                {"t": tid, "l": line.id, "m": machine_id, "k": f"{tag}|{k}", "a": at, "b": at + timedelta(minutes=minutes),
                 "c": code})
        n = 0
        for wk in range(4):
            for i in range(2):
                n += 1
                stop(filler.id, "E-101", BASE + timedelta(days=7 * wk + i, hours=8), 30, n)
            for i in range(4):
                n += 1
                stop(capper.id, "S-02", BASE + timedelta(days=7 * wk + i, hours=14), 38, n)
        for i in range(6):
            n += 1
            stop(filler.id, "E-101", WEEK + timedelta(days=i, hours=8), 30, n)
        for i, m in enumerate((38, 38, 37)):
            n += 1
            stop(capper.id, "S-02", WEEK + timedelta(days=i, hours=14), m, n)
        # a planned stop is not a stop
        stop(filler.id, "PM", WEEK + timedelta(days=1, hours=2), 240, "planned")
        conn.execute(text("update downtime_event set planned = true where natural_key = :k"), {"k": f"{tag}|planned"})
        for d in range(35):
            at = BASE + timedelta(days=d, hours=6)
            conn.execute(text(
                "insert into production_run (tenant_id, line_id, natural_key, shift, started_at, ended_at, good_count, "
                "scrap_count, ideal_cycle_seconds) values (:t, :l, :k, 'Early', :a, :b, 7000, 100, 3.0)"),
                {"t": tid, "l": line.id, "k": f"{tag}|r{d}", "a": at, "b": at + timedelta(hours=8)})
        conn.execute(text(
            "insert into work_order (tenant_id, machine_id, external_id, opened_at, closed_at, raw_part_ref, wo_type, "
            "description) values (:t, :m, 'WO-1042', :a, :b, '1756-IB16', 'corrective', 'Replaced input card')"),
            {"t": tid, "m": capper.id, "a": datetime(2026, 12, 1, 9, tzinfo=timezone.utc),
             "b": datetime(2026, 12, 1, 11, tzinfo=timezone.utc)})
    return {"line": str(line.id), "filler": str(filler.id), "change": str(ch.id), "tag": tag}


def test_manager_sees_what_changed_and_why(api, engine, people):
    ids = seed(engine, people)
    c = api("owner")

    r = c.get(f"/lines/{ids['line']}/what-changed")
    assert r.status_code == 200, r.text
    b = r.json()
    res = b["result"]
    assert b["stops_from"] == "stops" and res["stops_week"] == 9 and res["stops_baseline"] == 24
    assert res["card"]["text"] == ("Downtime up 38% (212 to 293 min): Filler E-101 tripled after a PLC change on "
                                   "Dec 3 (rung 14, by J. Diaz).")
    assert res["card"]["driver_refs"][1] == f"plc_change:{ids['change']}"
    assert [x["key"] for x in res["changes"]] == ["line|downtime", "machine|FILLER", "fault|FILLER|E-101"]
    fault = res["changes"][2]
    assert fault["drivers"][0]["kind"] == "plc_change" and fault["drivers"][0]["by"] == "J. Diaz"
    assert fault["drivers"][0]["citations"] == ["MainProgram/Faults rung 14"]
    assert b["machine_ids"]["Filler"] == ids["filler"]
    rows = {s["key"]: s["rows"] for s in b["sources"]}
    assert rows["stops"] == 33 and rows["plc_changes"] == 1 and rows["part_swaps"] == 1 and rows["runs"] == 35
    # the Capper part swap is a record, but the Capper did not change: it is not cited
    assert all(d["kind"] != "part_swap" for x in res["changes"] for d in x["drivers"])

    s = c.get(f"/lines/{ids['line']}/what-changed/suggestion").json()["suggestion"]
    assert s["title"] == res["card"]["text"] and f"plc_change:{ids['change']}" in s["cites"]
    assert s["dedupe_key"].endswith("|line|downtime|2026-12-10")

    p = c.post(f"/lines/{ids['line']}/what-changed/phrase").json()
    assert p["label"] == "Rule result" and p["text"] == res["card"]["text"]

    # as of Dec 3 the week is Nov 27 to Dec 3; the PLC change came after that week's first stops: never cited
    past = c.get(f"/lines/{ids['line']}/what-changed", params={"as_of": "2026-12-03"}).json()["result"]
    assert past["week"] == {"start": "2026-11-27", "end": "2026-12-03", "days": 7}
    assert all(d["kind"] != "plc_change" for x in past["changes"] for d in x["drivers"])

    # nothing leaks to another company
    assert api("other").get(f"/lines/{ids['line']}/what-changed").status_code == 404


def test_a_line_with_no_stops_says_what_to_upload(api, engine, people):
    from store import lines, plants, tenant_session

    tid, owner = people["owner"]
    with tenant_session(engine, tid, owner) as s:
        line = lines.create(s, plants.create(s, f"Empty {uuid.uuid4().hex[:6]}").id, "Empty line")
    b = api("owner").get(f"/lines/{line.id}/what-changed").json()
    assert b["stops_from"] == "none" and "Upload a MES downtime export" in b["empty"]
    assert b["result"]["changes"] == []
