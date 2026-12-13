"""E2E (brief 194): plant in a box. One bad day per test, played against a simulated packaging line with ground truth, served at
once over OPC UA, MQTT Sparkplug B, a SQL stop table and a watched folder of CSV exports, with the collector reading it read-only
and the API storing what it sends. The check is what the API stored versus what the simulator really did (no lost or duplicate
stops, counts and availability within a point or exactly the documented gap), the connection health page (a warning that clears),
zero write attempts to any simulated plant system, and a collector that never crashes with memory that stays flat.

The shift is time compressed (8 simulated hours in seconds). The API is the real routes on the e2e suite's in-memory store
stand-ins, as in test_live_connection.py; nothing leaves the machine. SIMULATED: this is never validation on a real plant.
"""
from __future__ import annotations

import asyncio
import json

import pytest

pytest.importorskip("asyncua")
pytest.importorskip("amqtt")
plantsim = pytest.importorskip("plantsim")

from plantsim import report as rp  # noqa: E402
from plantsim.rig import Rig  # noqa: E402
from plantsim.scenario import get_scenario, scenario_names  # noqa: E402


def play(name: str):
    return asyncio.run(asyncio.wait_for(Rig(get_scenario(name)).run(), 240))


def explain(r) -> str:
    return "\n".join([f"{r.scenario.name}: error {r.error}"] + [f"  {'ok ' if c.ok else 'FAIL'} {c.name}: {c.detail}"
                                                                 for c in r.checks if not c.ok])


@pytest.mark.parametrize("name", scenario_names())
def test_scenario(name):
    r = play(name)
    assert r.error is None, explain(r)
    assert r.checks, "a scenario must check something"
    assert r.ok, explain(r)


def test_report_for_a_run_is_written_and_labelled(tmp_path):
    r = play("normal_shift")
    md, js = rp.write(rp.to_json(rp.SIM_LABEL, [rp.scenario_result(r)]), tmp_path)
    assert "SIMULATED TEST" in md.read_text(encoding="utf-8")
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["scenarios"][0]["ground_truth"]["stops"] and data["passed"] == 1
