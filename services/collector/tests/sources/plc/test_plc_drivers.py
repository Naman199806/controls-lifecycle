"""Each driver against its simulator: reads, scaling, bad tags, disconnects, PLC restarts. Localhost only."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
import struct

import pytest
sys.path.insert(0, str(Path(__file__).parent))

from sims import CipSim, McSim, ModbusSim, S7Sim

from collector.sources.plc import (MitsubishiSource, ModbusSource, PollBudget, RockwellSource, SiemensSource,
                                   PlcUnreachable)

FAST = PollBudget(max_requests_per_s=100)


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 30))


def f32_regs(x: float) -> tuple[int, int]:
    return struct.unpack(">HH", struct.pack(">f", x))


async def vals(src, addrs):
    return {v.address: v for v in await src.read(addrs)}


# ---- Modbus ---------------------------------------------------------------------------------------
def modbus_sim():
    hi, lo = f32_regs(12.5)
    return ModbusSim(holding={100: 215, 101: 0xFFFF, 102: 1, 103: 2, 110: hi, 111: lo, 120: lo, 121: hi},
                     inputs={5: 77}, coils={3: 1, 4: 0}, discrete={9: 1})


def test_modbus_all_tables_types_and_scaling():
    async def go():
        sim = await modbus_sim().start()
        src = ModbusSource("127.0.0.1", port=sim.port, budget=FAST)
        await src.connect()
        got = await vals(src, ["hr:100:i16*0.1", "hr:101:i16", "hr:101", "hr:102:u32", "hr:110:f32", "hr:120:f32s",
                               "ir:5+10", "co:3", "co:4", "di:9"])
        await src.close()
        await sim.stop()
        return got, sim.seen

    got, seen = run(go())
    assert got["hr:100:i16*0.1"].value == 21.5
    assert got["hr:101:i16"].value == -1 and got["hr:101"].value == 65535
    assert got["hr:102:u32"].value == (1 << 16) | 2
    assert got["hr:110:f32"].value == 12.5 and got["hr:120:f32s"].value == 12.5
    assert got["ir:5+10"].value == 87
    assert (got["co:3"].value, got["co:4"].value, got["di:9"].value) == (True, False, True)
    assert all(v.good for v in got.values())
    assert set(seen) <= {1, 2, 3, 4}


def test_modbus_neighbours_share_a_request_and_bad_addresses_are_bad_quality_not_errors():
    async def go():
        sim = await modbus_sim().start()
        src = ModbusSource("127.0.0.1", port=sim.port, budget=FAST)
        await src.connect()
        got = await vals(src, ["hr:100", "hr:101", "hr:102", "hr:5000", "hr:oops", "hr:100:f64"])
        await src.close()
        await sim.stop()
        return got, sim.seen

    got, seen = run(go())
    assert [got[a].good for a in ("hr:100", "hr:101", "hr:102")] == [True] * 3
    assert not got["hr:5000"].good and not got["hr:oops"].good and not got["hr:100:f64"].good
    assert seen.count(3) == 2        # one packet for the three neighbours, one refused read for hr:5000


def test_modbus_disconnect_then_restart_recovers_after_reconnect():
    async def go():
        sim = await modbus_sim().start()
        src = ModbusSource("127.0.0.1", port=sim.port, budget=FAST, timeout_s=1)
        await src.connect()
        await sim.kick()
        with pytest.raises(PlcUnreachable):
            await src.read(["hr:100"])
        assert not src.connected
        await sim.restart()
        await src.connect()
        (v,) = await src.read(["hr:100"])
        await src.close()
        await sim.stop()
        return v

    assert run(go()).value == 215


def test_connect_to_a_dead_port_is_a_clear_error():
    async def go():
        sim = await ModbusSim().start()
        port = sim.port
        await sim.stop()
        with pytest.raises(PlcUnreachable, match="cannot reach modbus PLC"):
            await ModbusSource("127.0.0.1", port=port, timeout_s=1).connect()

    run(go())


# ---- Mitsubishi MC --------------------------------------------------------------------------------
def test_mitsubishi_d_m_x_y_and_types():
    hi, lo = f32_regs(3.25)
    mem = {("D", 100): 500, ("D", 101): 0xFFFE, ("D", 200): lo, ("D", 201): hi, ("M", 10): 1, ("M", 11): 0,
           ("X", 0x1F): 1, ("Y", 0x20): 1}

    async def go():
        sim = await McSim(mem).start()
        src = MitsubishiSource("127.0.0.1", port=sim.port, budget=FAST)
        await src.connect()
        got = await vals(src, ["D100*0.1", "D101:i16", "D200:f32", "M10", "M11", "X1F", "Y20", "D9000", "D100:i16:x", "Q5"])
        await src.close()
        await sim.stop()
        return got, sim.seen

    got, seen = run(go())
    assert got["D100*0.1"].value == 50.0 and got["D101:i16"].value == -2 and got["D200:f32"].value == 3.25
    assert (got["M10"].value, got["M11"].value, got["X1F"].value, got["Y20"].value) == (True, False, True, True)
    assert not got["D9000"].good and not got["D100:i16:x"].good and not got["Q5"].good
    assert set(seen) == {0x0401}


def test_mitsubishi_restart():
    async def go():
        sim = await McSim({("D", 1): 9}).start()
        src = MitsubishiSource("127.0.0.1", port=sim.port, budget=FAST, timeout_s=1)
        await src.connect()
        await sim.restart()
        with pytest.raises(PlcUnreachable):
            await src.read(["D1"])
        await src.connect()
        (v,) = await src.read(["D1"])
        await src.close()
        await sim.stop()
        return v.value

    assert run(go()) == 9


# ---- Siemens S7 -----------------------------------------------------------------------------------
def s7_sim(**kw):
    db1 = bytearray(32)
    db1[0] = 0b0000_0100
    struct.pack_into(">H", db1, 2, 1234)
    struct.pack_into(">h", db1, 4, -5)
    struct.pack_into(">f", db1, 8, 7.5)
    struct.pack_into(">I", db1, 12, 70000)
    db1[16] = 200
    mem = bytearray(64)
    mem[0] = 1
    struct.pack_into(">H", mem, 2, 42)
    return S7Sim({1: db1}, mem, **kw)


def test_s7_db_and_flag_addresses():
    async def go():
        sim = await s7_sim().start()
        src = SiemensSource("127.0.0.1", port=sim.port, rack=0, slot=2, budget=FAST)
        await src.connect()
        got = await vals(src, ["DB1.DBX0.2", "DB1.DBX0.0", "DB1.DBW2", "DB1.DBW4:i16", "DB1.DBD8:real", "DB1.DBD12",
                               "DB1.DBB16", "DB1.DBW2*0.1", "M0.0", "MW2", "DB9.DBW0", "DB1.DBW500", "DB1.DBX0", "foo"])
        await src.close()
        await sim.stop()
        return got, sim

    got, sim = run(go())
    assert got["DB1.DBX0.2"].value is True and got["DB1.DBX0.0"].value is False
    assert got["DB1.DBW2"].value == 1234 and got["DB1.DBW4:i16"].value == -5
    assert got["DB1.DBD8:real"].value == 7.5 and got["DB1.DBD12"].value == 70000 and got["DB1.DBB16"].value == 200
    assert got["DB1.DBW2*0.1"].value == pytest.approx(123.4)
    assert got["M0.0"].value is True and got["MW2"].value == 42
    for bad in ("DB9.DBW0", "DB1.DBW500", "DB1.DBX0", "foo"):
        assert not got[bad].good
    assert sim.tsaps == [0x0102]
    assert set(sim.seen) <= {0xF0, 0x04}


def test_s7_1200_with_put_get_disabled_says_so_and_never_crashes():
    async def go():
        sim = await s7_sim(put_get=False).start()
        src = SiemensSource("127.0.0.1", port=sim.port, rack=0, slot=1, budget=FAST)
        await src.connect()
        got = await vals(src, ["DB1.DBW2"])
        await src.close()
        await sim.stop()
        return got, sim.tsaps

    got, tsaps = run(go())
    assert not got["DB1.DBW2"].good and tsaps == [0x0101]


def test_s7_restart():
    async def go():
        sim = await s7_sim().start()
        src = SiemensSource("127.0.0.1", port=sim.port, budget=FAST, timeout_s=1)
        await src.connect()
        await sim.restart()
        with pytest.raises(PlcUnreachable):
            await src.read(["DB1.DBW2"])
        await src.connect()
        (v,) = await src.read(["DB1.DBW2"])
        await src.close()
        await sim.stop()
        return v.value

    assert run(go()) == 1234


# ---- Rockwell Logix -------------------------------------------------------------------------------
LOGIX = {"Line1_Speed": ("REAL", 61.5), "Count": ("DINT", 123456), "Running": ("BOOL", True), "Filler.State": ("INT", 3),
         "Recipe.Step[3].Time": ("DINT", 90), "Fault": ("SINT", -2), "Program:Main.Cnt": ("DINT", 8), "Filler": ("STRUCT", 0)}


def test_logix_atomic_member_array_program_scope_and_scaling():
    async def go():
        sim = await CipSim(LOGIX).start()
        src = RockwellSource("127.0.0.1", port=sim.port, slot=3, budget=FAST)
        await src.connect()
        got = await vals(src, ["Line1_Speed", "Count", "Running", "Filler.State", "Recipe.Step[3].Time", "Fault",
                               "Program:Main.Cnt", "Count*0.001", "Filler", "NoSuchTag", "bad name!", "Recipe.Step[4].Time"])
        await src.close()
        await sim.stop()
        return got, sim

    got, sim = run(go())
    assert got["Line1_Speed"].value == 61.5 and got["Count"].value == 123456 and got["Running"].value is True
    assert got["Filler.State"].value == 3 and got["Recipe.Step[3].Time"].value == 90 and got["Fault"].value == -2
    assert got["Program:Main.Cnt"].value == 8 and got["Count*0.001"].value == pytest.approx(123.456)
    for bad in ("Filler", "NoSuchTag", "bad name!", "Recipe.Step[4].Time"):
        assert not got[bad].good
    assert set(sim.seen) <= {0x4C, 0x0A, 0x52} and set(sim.slots) == {3}


def test_logix_multi_tag_packet_batches_and_respects_max_tags_per_packet():
    async def go(per_packet):
        sim = await CipSim(LOGIX).start()
        src = RockwellSource("127.0.0.1", port=sim.port, budget=PollBudget(max_requests_per_s=100, max_tags_per_packet=per_packet))
        await src.connect()
        await src.read(["Line1_Speed", "Count", "Running", "Filler.State", "Fault"])
        n = src.requests_sent
        await src.close()
        await sim.stop()
        return n, sim.seen.count(0x52)

    assert run(go(20)) == (1, 1)
    assert run(go(2)) == (3, 3)


def test_logix_restart_and_bad_tag_do_not_poison_the_session():
    async def go():
        sim = await CipSim(LOGIX).start()
        src = RockwellSource("127.0.0.1", port=sim.port, budget=FAST, timeout_s=1)
        await src.connect()
        assert not (await vals(src, ["Missing"]))["Missing"].good
        assert (await vals(src, ["Count"]))["Count"].good
        await sim.restart()
        with pytest.raises(PlcUnreachable):
            await src.read(["Count"])
        await src.connect()
        out = (await vals(src, ["Count"]))["Count"].value
        await src.close()
        await sim.stop()
        return out

    assert run(go()) == 123456


# ---- Source interface: subscribe emits the same Value samples --------------------------------------
def test_subscribe_polls_and_emits_values_on_change():
    async def go():
        sim = await modbus_sim().start()
        src = ModbusSource("127.0.0.1", port=sim.port, budget=FAST, poll_seconds=0.05)
        await src.connect()
        got = []
        await src.subscribe(["hr:100"], got.append, period_ms=50)
        await asyncio.sleep(0.3)
        await src.close()
        await sim.stop()
        return got

    got = run(go())
    assert got and got[0].address == "hr:100" and got[0].value == 215 and got[0].ts.tzinfo is not None
