"""E2E (brief 149): a line with no stop log gets its stop history from CMMS work orders.

1. A plant sets up Line 2 with its four machines.
2. The planner uploads the line's Maximo-style work-order export with the line's machine names. Fixed rules find
   the breakdowns (PM work and the boiler are left out, with reasons), time each from the most trusted field,
   and merge the two filler orders for the same jam into one stop.
3. The planner excludes one stop that was not a real stop and confirms once, with their name. The server re-runs
   the rules on the same file; the confirmed list comes back in the stop-log shape the impact rule takes, labelled
   "stops found in work orders", with the sentence the pilot report prints.
4. When brief 140's impact rule is present, every confirmed stop builds an ``ImpactStop`` and the stop with no
   end is left out and counted, like any stop log.

Routers run on the in-memory store stand-ins (services/api/tests) until main.py registers derived_stops (see the
PR's integration notes). Synthetic files only; no database, no LLM, no network. Read-only toward the CMMS.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXPORT = ROOT / "packages" / "rules" / "tests" / "fixtures" / "stops_from_wo" / "maximo_style.csv"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


@pytest.fixture
def client(monkeypatch):
    from api.routes import derived_stops, machines, plants
    from v3_harness import install_fake_store, make_client

    install_fake_store(monkeypatch)
    c, _ = make_client(plants.router, machines.router, derived_stops.router)
    return c


def test_work_orders_to_confirmed_stops_for_the_impact_rule(client):
    c = client
    # 1. the line and its machines, named as the CMMS names them
    pid = c.post("/plants", json={"name": "Lakeside Bottling"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 2"}).json()["id"]
    for name in ("Filler", "Capper", "Labeler", "Case packer"):
        assert c.post(f"/lines/{lid}/machines", json={"name": name}).status_code == 201
    assets = [m["name"] for m in c.get(f"/lines/{lid}/machines").json()["items"]]

    # 2. find the stops in the export
    upload = {"file": ("line2-work-orders.csv", EXPORT.read_bytes(), "text/csv")}
    r = c.post("/derived-stops/find", files=upload, data={"line_assets": json.dumps(assets)})
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["label"] == "Stops found in work orders" and found["format"] == "maximo"
    left_out = {o["work_order_id"]: [x["rule"] for x in o["reasons"] if not x["for_breakdown"]]
                for o in found["considered"] if not o["is_breakdown"]}
    assert left_out == {"WO1002": ["type", "pm_schedule"], "WO1005": ["asset_not_on_line"]}
    filler = found["stops"][0]
    assert filler["work_orders"] == ["WO1001", "WO1006"] and filler["minutes"] == 80.0
    assert filler["duration_method"] == "opened_completed_capped"
    assert {s["duration_method"] for s in found["stops"]} == {
        "downtime_field", "started_completed", "opened_completed_capped", "no_end"}

    # 3. a person excludes the guard-bolt repair (the case packer never stopped) and confirms
    r = c.post("/derived-stops/confirm", files=upload, data={
        "line_assets": json.dumps(assets), "excluded_refs": json.dumps(["wo:WO1004"]),
        "reviewed_by": "Dana Ortiz, maintenance planner"})
    assert r.status_code == 200, r.text
    ok = r.json()
    assert ok["file_sha256"] == found["file_sha256"] and ok["excluded_refs"] == ["wo:WO1004"]
    assert [s["ref"] for s in ok["impact_stops"]] == ["wo:WO1001+WO1006", "wo:WO1003", "wo:WO1007"]
    assert ok["method_note"] == (
        "Stops found in work orders (3 stops, not a stop log): 1 timed by downtime field on the work order, "
        "1 timed by opened to completed, capped at 8 hours, 1 with no end time, left out of the impact numbers.")



def test_confirmed_stops_feed_the_impact_rule_like_a_stop_log(client):
    # 4. the impact rule (brief 140) takes them like any stop log
    impact = pytest.importorskip("rules.impact", reason="brief 140's impact rule is not merged yet")
    assets = ["Filler", "Capper", "Labeler", "Case packer"]
    upload = {"file": ("line2-work-orders.csv", EXPORT.read_bytes(), "text/csv")}
    ok = client.post("/derived-stops/confirm", files=upload, data={
        "line_assets": json.dumps(assets), "excluded_refs": json.dumps(["wo:WO1004"]),
        "reviewed_by": "Dana Ortiz, maintenance planner"}).json()
    stops = [impact.ImpactStop(start=datetime.fromisoformat(s["start"]),
                               end=datetime.fromisoformat(s["end"]) if s["end"] else None,
                               machine=s["machine"], fault_code=s["fault_code"], ref=s["ref"])
             for s in ok["impact_stops"]]
    result = impact.compute(baseline=impact.ImpactWindow(date(2026, 11, 1), date(2026, 11, 30)),
                            pilot=impact.ImpactWindow(date(2026, 12, 1), date(2026, 12, 30)), stops=stops)
    b = result.baseline
    assert (b.records_in, b.excluded_missing_end, b.stops, b.downtime_minutes) == (3, 1, 2, 125.0)
