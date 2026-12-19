"""Brief 281: the saved signal map, the runner reading it, and the 10-minute watch. Simulated source, no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Sequence

import pytest

from collector.errors import CollectorConfigError
from collector.mapping import ConnectionConfig, load_signal_map, parse_connection_config, save_signal_map
from collector.mapping.watch import check_map, report, watch_and_check
from collector.sources import Node, Source, Value

T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
CID = "0193a0b0-0000-7000-8000-000000000281"

ITEMS = [
    {"address": "Program:Filler.Filler_Running", "machine_id": "m1", "machine_name": "Filler", "role": "run_state"},
    {"address": "Program:Filler.Good_Count", "machine_id": "m1", "machine_name": "Filler", "role": "good_count"},
    {"address": "Line_EStop_OK", "machine_id": "m1", "machine_name": "Filler", "role": "e_stop",
     "params": {"polarity": "true_means_ok"}},
]


def test_map_round_trips_and_keeps_quotes_and_unicode(tmp_path):
    items = [{"address": 'ns=2;s="Fill\\er" Ü', "machine_name": "Füller 2", "role": "run_state"}, *ITEMS]
    p = tmp_path / "sub" / "signal-map.toml"
    assert save_signal_map(p, items) == 4
    m = load_signal_map(p)
    assert m.status == "mapped" and m.addresses == sorted(i["address"] for i in items)
    assert [i for i in m.items if i["role"] == "e_stop"][0]["params"]["polarity"] == "true_means_ok"
    assert not list(tmp_path.glob("**/*.tmp"))


@pytest.mark.parametrize("bad,match", [
    ([{"address": "a", "role": "run_state", "value": 1}], "unknown keys"),
    ([{"address": "a", "role": "setpoint"}], "role must be"),
    ([{"address": "", "role": "run_state"}], "address"),
    ([{"address": "a\nb", "role": "run_state"}], "control characters"),
    ([{"address": "a", "role": "run_state"}, {"address": "a", "role": "good_count"}], "twice"),
    ([{"address": "a", "role": "e_stop", "polarity": "sideways"}], "polarity"),
])
def test_bad_maps_are_refused_and_nothing_is_saved(tmp_path, bad, match):
    p = tmp_path / "m.toml"
    with pytest.raises(CollectorConfigError, match=match):
        save_signal_map(p, bad)
    assert not p.exists()


def test_failed_save_keeps_the_previous_map(tmp_path):
    p = tmp_path / "m.toml"
    save_signal_map(p, ITEMS)
    with pytest.raises(CollectorConfigError):
        save_signal_map(p, [{"address": "x", "role": "nope"}])
    assert len(load_signal_map(p).items) == 3


def test_loader_refuses_hand_edited_write_keys(tmp_path):
    p = tmp_path / "m.toml"
    p.write_text('[[signal]]\naddress = "a"\nrole = "run_state"\nwrite_value = 1\n', encoding="utf-8")
    with pytest.raises(CollectorConfigError, match="unknown keys"):
        load_signal_map(p)
    p.write_text('write = true\n', encoding="utf-8")
    with pytest.raises(CollectorConfigError, match="unknown top-level"):
        load_signal_map(p)


def test_config_resolves_signal_map_file_next_to_the_config(tmp_path):
    raw = {"api_url": "https://api.example.test", "connection_id": CID, "signal_map_file": "signal-map.toml",
           "source": {"kind": "opcua", "endpoint": "opc.tcp://x"}}
    assert parse_connection_config(raw, base_dir=tmp_path).signal_map_file == tmp_path / "signal-map.toml"
    del raw["signal_map_file"]
    assert parse_connection_config(raw, base_dir=tmp_path).signal_map_file is None


class SimPlc(Source):
    """A filler that runs 2 minutes, stops 2 minutes. `values` maps address -> fn(seconds) -> value."""
    kind = "opcua"

    def __init__(self, fns):
        super().__init__()
        self.fns, self.cb, self.subscribed, self.unsubscribed = fns, None, [], 0

    async def connect(self): ...
    async def close(self): ...
    async def browse(self, path=None): return [Node(a, a) for a in self.fns]
    async def read(self, addresses: Sequence[str]): return [Value(a, self.fns[a](0), T0) for a in addresses]

    async def subscribe(self, addresses, callback, *, period_ms=1000):
        self.subscribed.append(list(addresses))
        self.cb = callback

    async def unsubscribe(self):
        self.unsubscribed += 1

    def play(self, seconds, step=30):
        for t in range(0, seconds + 1, step):
            for a in self.subscribed[-1]:
                self.cb(Value(a, self.fns[a](t), T0 + timedelta(seconds=t)))


def running(t): return 1 if (t // 120) % 2 == 0 else 0
def count(t): return 3 * sum(1 for s in range(0, t + 1, 30) if running(s))


def watch(fns, items=ITEMS):
    sm = save_and_load(items)
    plc = SimPlc(fns)

    async def fake_sleep(seconds):
        plc.play(int(seconds))

    return asyncio.run(watch_and_check(plc, sm, minutes=10, sleep=fake_sleep)), plc


def save_and_load(items, tmp=[None]):
    import tempfile, pathlib
    d = pathlib.Path(tempfile.mkdtemp())
    save_signal_map(d / "m.toml", items)
    return load_signal_map(d / "m.toml")


GOOD = {"Program:Filler.Filler_Running": running, "Program:Filler.Good_Count": count, "Line_EStop_OK": lambda t: 1}


def test_watch_confirms_a_healthy_machine_and_only_reads():
    checks, plc = watch(GOOD)
    assert checks["m1"].status == "confirmed"
    assert plc.subscribed == [sorted(GOOD)] and plc.unsubscribed == 1


def test_watch_flags_a_count_that_never_moves():
    checks, _ = watch({**GOOD, "Program:Filler.Good_Count": lambda t: 40})
    assert checks["m1"].status == "flagged"
    rep = report(checks)
    assert rep["m1"]["roles"]["good_count"]["reasons"]


def test_watch_flags_an_estop_that_reads_active_while_running():
    checks, _ = watch({**GOOD, "Line_EStop_OK": lambda t: 0})
    assert checks["m1"].checks["e_stop"].status == "flagged"


def test_unreported_signals_are_no_data():
    sm = save_and_load(ITEMS)
    assert check_map(sm, {})["m1"].status == "no_data"
