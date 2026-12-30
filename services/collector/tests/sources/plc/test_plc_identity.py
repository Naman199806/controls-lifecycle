"""Brief 377: each PLC driver asks the device who it is with the protocol's own read, and a device that refuses, answers
late or answers rubbish never stops the reading of values. Synthetic simulators, made-up serial numbers."""
from __future__ import annotations

import asyncio
import struct

import pytest
from sims import CipSim, McSim, ModbusSim, S7Sim

from collector.sources.plc import PLC_ADAPTERS, PollBudget

FAST = PollBudget(max_requests_per_s=100)


def _szl11(index: int, text: bytes, fw: bytes = b"\0\0\0\0") -> bytes:
    return struct.pack(">H", index) + text.ljust(20, b" ") + b"\0\0" + fw


def _szl1c(index: int, text: bytes) -> bytes:
    return struct.pack(">H", index) + text.ljust(32, b"\0")


def _sim(kind):
    if kind == "rockwell":
        sim = CipSim({"State": ("DINT", 3)})
        sim.identity = {"vendor": 1, "product": "1756-L85E/B Sample", "major": 33, "minor": 11, "serial": 0x00C0FFEE}
        return sim, "State", {"manufacturer": "Rockwell Automation", "product": "1756-L85E/B Sample",
                              "version": "33.11", "serial": "00C0FFEE"}
    if kind == "siemens":
        sim = S7Sim({1: bytearray([0, 3])})
        sim.identity = {0x001C: [_szl1c(4, b"Sample Siemens Equipment"), _szl1c(5, b"S C-SAMPLE0001"),
                                 _szl1c(7, b"CPU 1515-2 PN")],
                        0x0011: [_szl11(1, b"6ES7 515-2AM01-0AB0"), _szl11(7, b"Firmware", b"V\x02\x09\x03")]}
        return sim, "DB1.DBW0", {"manufacturer": "Sample Siemens Equipment", "serial": "S C-SAMPLE0001",
                                 "product": "CPU 1515-2 PN 6ES7 515-2AM01-0AB0", "version": "V2.9.3"}
    if kind == "modbus":
        sim = ModbusSim({0: 3})
        sim.identity = {0: "Sample Maker", 1: "PRD-1", 2: "V1.4", 4: "Sample Drive 400"}
        return sim, "hr:0", {"manufacturer": "Sample Maker", "product": "Sample Drive 400", "version": "V1.4"}
    sim = McSim({("D", 0): 3})
    sim.identity = {"model": "Q03UDVCPU"}
    return sim, "D0", {"product": "Q03UDVCPU"}


def _run(kind, sim, tag, scenario):
    async def go():
        await sim.start()
        src = PLC_ADAPTERS[kind]("127.0.0.1", port=sim.port, budget=FAST, timeout_s=0.5)
        try:
            await src.connect()
            who = await src.identify()
            value = (await src.read([tag]))[0]
            await scenario(src, who, value)
        finally:
            await src.close()
            await sim.stop()

    asyncio.run(go())


@pytest.mark.parametrize("kind", ["rockwell", "siemens", "modbus", "mitsubishi"])
def test_each_driver_says_who_the_device_is(kind):
    sim, tag, expected = _sim(kind)

    async def check(src, who, value):
        assert who == expected
        assert value.good and value.value == 3
        assert sim.connections == 1                      # asked on the same session

    _run(kind, sim, tag, check)


@pytest.mark.parametrize("kind", ["rockwell", "siemens", "modbus", "mitsubishi"])
@pytest.mark.parametrize("how", ["none", "rubbish", "silent"])
def test_a_refused_late_or_rubbish_answer_never_stops_the_values(kind, how):
    sim, tag, _ = _sim(kind)
    if how == "none":
        sim.identity = None
    else:
        sim.bad_identity = how

    async def check(src, who, value):
        assert who == {}
        assert value.good and value.value == 3
        assert src.connected

    _run(kind, sim, tag, check)


def test_when_asking_costs_the_session_the_next_connect_does_not_ask():
    sim, tag, _ = _sim("modbus")

    async def go():
        await sim.start()
        src = PLC_ADAPTERS["modbus"]("127.0.0.1", port=sim.port, budget=FAST, timeout_s=0.5)
        await src.connect()

        async def boom():
            await sim.stop()                             # the device goes away with the question
            raise OSError("gone")

        src._identity = boom
        with pytest.raises(Exception):
            await src.identify()
        await sim.start(sim.port)
        await src.connect()
        assert await src.identify() == {} and 0x2B not in sim.seen
        assert (await src.read([tag]))[0].value == 3
        await src.close()
        await sim.stop()

    asyncio.run(go())
