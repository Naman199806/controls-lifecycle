"""Brief 281 end to end: PLC program export -> suggested mappings with evidence -> saved collector map ->
10-minute live watch against a simulated PLC -> confirmed, or flagged when the values contradict the tag.

Synthetic program and simulator only. The simulated PLC is read-only by construction (a Source has no write)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

from collector.mapping import load_signal_map, save_signal_map
from collector.mapping.watch import report, watch_and_check
from collector.sources import Node, Source, Value
from parser.tagmap import ROLES, suggest_mappings

FIX = Path(__file__).resolve().parents[2] / "packages" / "parser" / "tests" / "fixtures" / "tagmap"
T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
MACHINES = [{"id": "m-filler", "name": "Filler 2"}, {"id": "m-capper", "name": "Capper 1"}]


class SimPlc(Source):
    kind = "opcua"

    def __init__(self, fns):
        super().__init__()
        self.fns, self.cb, self.addrs = fns, None, []

    async def connect(self): ...
    async def close(self): ...
    async def browse(self, path=None): return [Node(a, a) for a in self.fns]
    async def read(self, addresses: Sequence[str]): return [Value(a, self.fns[a](0), T0) for a in addresses]

    async def subscribe(self, addresses, callback, *, period_ms=1000):
        self.addrs, self.cb = list(addresses), callback

    async def unsubscribe(self): ...

    def play(self, seconds, step=30):
        for t in range(0, seconds + 1, step):
            for a in self.addrs:
                self.cb(Value(a, self.fns[a](t), T0 + timedelta(seconds=t)))


def running(t): return 1 if (t // 120) % 2 == 0 else 0
def count(t): return 3 * sum(1 for s in range(0, t + 1, 30) if running(s))


def sim_for(items, *, flat_count=False):
    fns = {}
    for i in items:
        role = i["role"]
        fns[i["address"]] = (running if role == "run_state" else (lambda t: 7) if flat_count and role == "good_count"
                             else count if role == "good_count" else (lambda t: 0) if role == "fault_code"
                             else (lambda t: 1 if running(t) and t % 60 == 0 else 0) if role == "cycle_complete"
                             else (lambda t: 0 if i.get("params", {}).get("polarity") == "true_means_stopped" else 1))
    return fns


def watch(plc, sm):
    async def fake_sleep(seconds):
        plc.play(int(seconds))
    return asyncio.run(watch_and_check(plc, sm, minutes=10, sleep=fake_sleep))


def draft_items(s, machine):
    ms = next(m for m in s.machines if m.machine == machine)
    out = []
    for role in ROLES:
        c = ms.best(role)
        assert c is not None and c.evidence, f"{machine} {role}"
        out.append({"address": c.address, "machine_id": ms.machine_id, "machine_name": machine, "role": role,
                    "polarity": c.polarity, "ideal_cycle_seconds": 2.0 if role == "good_count" else None})
    return out


def test_program_to_confirmed_map(tmp_path):
    s = suggest_mappings(FIX / "packaging_line.L5X", machines=MACHINES)
    items = [{k: v for k, v in it.items() if v is not None} for it in draft_items(s, "Filler")]
    assert {i["machine_id"] for i in items} == {"m-filler"}
    path = tmp_path / "signal-map.toml"
    assert save_signal_map(path, items) == 5
    sm = load_signal_map(path)
    checks = watch(SimPlc(sim_for(sm.items)), sm)
    assert checks["m-filler"].status == "confirmed", report(checks)


def test_a_count_that_never_moves_is_flagged_not_saved_silently(tmp_path):
    s = suggest_mappings(FIX / "packaging_line.L5X", machines=MACHINES)
    items = [{k: v for k, v in it.items() if v is not None} for it in draft_items(s, "Filler")]
    path = tmp_path / "signal-map.toml"
    save_signal_map(path, items)
    sm = load_signal_map(path)
    checks = watch(SimPlc(sim_for(sm.items, flat_count=True)), sm)
    rep = report(checks)["m-filler"]
    assert rep["status"] == "flagged"
    assert rep["roles"]["good_count"]["status"] == "flagged" and rep["roles"]["run_state"]["status"] == "flagged"
    assert rep["roles"]["fault_code"]["status"] == "confirmed"


def test_the_simulated_plc_and_the_new_modules_have_no_write_path():
    for cls in (SimPlc,):
        assert not [n for n in dir(cls) if "write" in n.lower() or "set_" in n.lower()]
    import collector.mapping.signal_map as sm_mod
    import collector.mapping.watch as w_mod
    for mod in (sm_mod, w_mod):
        text = Path(mod.__file__).read_text(encoding="utf-8")
        assert ".write_value" not in text and ".publish(" not in text and "write_attribute" not in text
