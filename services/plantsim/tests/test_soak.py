import asyncio

from collector.sources import OpcuaSource

from plantsim.servers.opcua import OpcuaPlc
from plantsim.soak import soak_source


def test_soak_against_a_simulated_opcua_server_connects_browses_samples_and_writes_nothing():
    async def go():
        plc = OpcuaPlc()
        await plc.start()
        stop = asyncio.Event()

        async def wiggle():
            i = 0
            while not stop.is_set():
                i += 1
                await plc.put("Speed", 100.0 + i)
                await asyncio.sleep(0.1)

        t = asyncio.create_task(wiggle())
        try:
            return await soak_source("sim", OpcuaSource(plc.endpoint), 3, period_ms=100, say=lambda *_: None), plc
        finally:
            stop.set()
            await t
            await plc.stop()

    res, plc = asyncio.run(asyncio.wait_for(go(), 60))
    assert res.error is None, res.error
    names = {c.name: c for c in res.checks}
    assert names["connects"].ok and names["browses"].ok and names["data quality"].ok and names["sample rate"].ok
    assert names["zero writes"].ok and plc.write_attempts == []


def test_soak_reports_an_unreachable_server_as_an_error_not_a_crash():
    res = asyncio.run(asyncio.wait_for(soak_source("nobody", OpcuaSource("opc.tcp://127.0.0.1:9/x"), 1,
                                                   say=lambda *_: None), 60))
    assert not res.ok and res.error
