"""Brief 210: the plant rig is deterministic. The same scenario (same seed) played twice stores exactly the same stops and counts,
byte for byte, whatever the speed of the machine. No tolerance here: a difference is a timing dependency in the rig or a real
collector bug (lost stop on reconnect), never something to loosen."""
from __future__ import annotations

import asyncio
import json

import pytest

pytest.importorskip("asyncua")
pytest.importorskip("amqtt")
pytest.importorskip("plantsim")

from plantsim.rig import Rig  # noqa: E402
from plantsim.scenario import get_scenario, scenario_names  # noqa: E402


def play(name: str) -> str:
    rig = Rig(get_scenario(name))
    r = asyncio.run(asyncio.wait_for(rig.run(), 300))
    assert r.error is None, r.error
    return json.dumps(rig.stored, sort_keys=True)


@pytest.mark.parametrize("name", scenario_names())
def test_same_seed_stores_the_same_stops_twice(name, caplog):
    first, second = play(name), play(name)
    broke = [r for r in caplog.records if r.name == "api.errors" and r.getMessage() == "unhandled_exception"]
    assert not broke, f"{name}: the rig's API answered {len(broke)} calls with an error of its own"     # a stand-in is missing
    assert first == second, f"{name}: two runs of the same seed stored different data"
