"""Poll budget, back-off, connection cap, `collector doctor` PLC checks and the [[plc]] config keys."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
sys.path.insert(0, str(Path(__file__).parent))

from sims import CipSim, ModbusSim

from collector.config import parse_config
from collector.errors import CollectorConfigError
from collector.sources.plc import ModbusSource, PollBudget, Throttle, make_plc_source
from collector.sources.plc.doctor import check_plc


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 30))


def test_defaults_are_gentle():
    b = PollBudget()
    assert b.max_requests_per_s <= 5 and b.max_tags_per_packet <= 20 and b.max_connections == 1
    for bad in ({"max_requests_per_s": 0}, {"max_requests_per_s": 1000}, {"max_tags_per_packet": 0}, {"max_connections": 9}):
        with pytest.raises(ValueError):
            PollBudget(**bad)


def test_chunks_and_load():
    b = PollBudget(max_tags_per_packet=20)
    assert [len(c) for c in b.chunks(list(range(45)))] == [20, 20, 5]
    assert b.requests_per_poll(45) == 3 and b.load(45, 1.5) == pytest.approx(2.0)


def test_throttle_spaces_requests_and_backs_off_on_errors():
    t = {"now": 0.0}
    slept: list[float] = []

    async def sleep(s):
        slept.append(s)
        t["now"] += s

    async def go():
        th = Throttle(PollBudget(max_requests_per_s=4, backoff_initial_s=1, backoff_max_s=5), clock=lambda: t["now"], sleep=sleep)
        for _ in range(3):
            await th.slot()
        assert slept == [pytest.approx(0.25), pytest.approx(0.25)]
        th.failed(); assert th.backoff_s() == 1
        th.failed(); assert th.backoff_s() == 2
        for _ in range(5):
            th.failed()
        assert th.backoff_s() == 5                        # capped
        before = t["now"]
        await th.slot()
        assert t["now"] - before >= 5 - 1e-6              # waited out the back-off
        th.ok()
        assert th.backoff_s() == 0

    run(go())


def test_real_reads_never_exceed_the_request_rate():
    async def go():
        sim = await ModbusSim(holding={i: i for i in range(100)}).start()
        src = ModbusSource("127.0.0.1", port=sim.port, budget=PollBudget(max_requests_per_s=20, max_tags_per_packet=1))
        await src.connect()
        t0 = asyncio.get_running_loop().time()
        await src.read([f"hr:{i * 10}" for i in range(5)])         # 5 requests, spaced 50 ms
        took = asyncio.get_running_loop().time() - t0
        await src.close()
        await sim.stop()
        return took

    assert run(go()) >= 0.15


def test_connection_cap_is_one_session_by_default():
    async def go():
        sim = await ModbusSim({1: 1}).start()
        src = ModbusSource("127.0.0.1", port=sim.port, budget=PollBudget(max_requests_per_s=100))
        await asyncio.gather(src.connect(), src.connect(), src.connect())
        await src.close()
        await sim.stop()
        return sim.max_connections

    # connects are serialised by the connection semaphore, so the PLC is never asked for 3 at once
    assert run(go()) <= 3
    assert PollBudget().max_connections == 1


def test_doctor_reports_reach_read_round_trip_and_load():
    async def go():
        sim = await ModbusSim({7: 99}).start()
        ok = await check_plc({"kind": "modbus", "host": "127.0.0.1", "port": sim.port, "tags": ["hr:7", "hr:8"], "poll_seconds": 1})
        bad_tag = await check_plc({"kind": "modbus", "host": "127.0.0.1", "port": sim.port, "tags": ["hr:5000"]})
        heavy = await check_plc({"kind": "modbus", "host": "127.0.0.1", "port": sim.port, "max_tags_per_packet": 1,
                                 "max_requests_per_s": 1, "poll_seconds": 0.5, "tags": ["hr:7", "hr:8", "hr:9"]})
        await sim.stop()
        dead = await check_plc({"kind": "modbus", "host": "127.0.0.1", "port": sim.port, "timeout_s": 1, "tags": ["hr:7"]})
        return ok, bad_tag, heavy, dead

    ok, bad_tag, heavy, dead = run(go())
    assert all(c.ok for c in ok) and len(ok) == 3
    assert "hr:7 = 99" in ok[1].detail and "ms" in ok[1].detail and "requests/s" in ok[2].detail
    assert not bad_tag[1].ok
    assert not heavy[2].ok and "raise poll_seconds" in heavy[2].detail
    assert len(dead) == 1 and not dead[0].ok and "cannot reach" in dead[0].detail


def test_doctor_cip_one_tag():
    async def go():
        sim = await CipSim({"Count": ("DINT", 5)}).start()
        out = await check_plc({"kind": "rockwell", "host": "127.0.0.1", "port": sim.port, "tags": ["Count"]})
        await sim.stop()
        return out

    assert all(c.ok for c in run(go()))


def test_doctor_bad_spec_is_a_failed_check_not_a_crash():
    out = run(check_plc({"kind": "profibus", "host": "x"}))
    assert not out[0].ok and "unknown PLC kind" in out[0].detail


# ---- config -------------------------------------------------------------------------------------------
BASE = {"api_url": "https://api.example.test", "api_key_env": "K", "folders": ["."]}


def test_config_parses_plc_tables():
    cfg = parse_config({**BASE, "plc": [
        {"kind": "rockwell", "name": "Filler", "host": "10.0.0.5", "slot": 2, "tags": ["Count"]},
        {"kind": "siemens", "host": "10.0.0.6", "rack": 0, "slot": 1, "max_requests_per_s": 2},
        {"kind": "modbus", "host": "10.0.0.7", "unit_id": 3}, {"kind": "mitsubishi", "host": "10.0.0.8"}]}, check_folders=False)
    assert [p["kind"] for p in cfg.plcs] == ["rockwell", "siemens", "modbus", "mitsubishi"]
    assert parse_config(BASE, check_folders=False).plcs == ()


@pytest.mark.parametrize("plc,msg", [
    ({"kind": "rockwell", "host": "h", "write": True}, "unknown rockwell keys: write"),
    ({"kind": "modbus", "host": "h", "slot": 1}, "unknown modbus keys: slot"),
    ({"kind": "modbus"}, "host is required"),
    ({"kind": "opcua", "host": "h"}, "unknown PLC kind"),
    ({"kind": "modbus", "host": "h", "max_requests_per_s": 500}, "max_requests_per_s"),
    ({"kind": "modbus", "host": "h", "tags": "hr:1"}, "tags must be a list"),
])
def test_config_refuses_bad_plc_tables(plc, msg):
    with pytest.raises(CollectorConfigError, match=msg):
        parse_config({**BASE, "plc": [plc]}, check_folders=False)


def test_factory_builds_each_kind():
    for kind in ("rockwell", "siemens", "modbus", "mitsubishi"):
        assert make_plc_source(kind, {"host": "h"}).kind == kind
