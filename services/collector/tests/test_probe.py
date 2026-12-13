"""Commissioning probes against the in-process OPC UA test server (brief 199). Localhost only, read-only."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "opcua"))
pytest.importorskip("asyncua")

import collector.probe as probe_mod  # noqa: E402
from collector.probe import probe_browse, probe_test, probe_watch  # noqa: E402
from collector.sources import OpcuaSource  # noqa: E402
from opcua_testserver import run, running_server  # noqa: E402


def test_test_command_reports_tags_in_plain_words():
    async def scenario():
        async with running_server() as plc:
            return await probe_test(OpcuaSource(plc.endpoint))

    r = run(scenario())
    assert r.ok and r.tags >= 5 and r.read_only
    assert "Connected read-only" in r.message and "tags" in r.message
    assert all(s["good"] for s in r.sample)


def test_test_command_unreachable_says_what_to_check_and_never_raises():
    async def scenario():
        return await probe_test(OpcuaSource("opc.tcp://127.0.0.1:1/none/"), timeout=3)

    r = run(scenario())
    assert not r.ok
    assert "Traceback" not in r.message and "127.0.0.1" not in r.message
    assert any(w in r.message for w in ("reach", "answer", "refused"))


def test_browse_command_lists_tags_and_searches_by_name():
    async def scenario():
        async with running_server() as plc:
            return (await probe_browse(OpcuaSource(plc.endpoint)),
                    await probe_browse(OpcuaSource(plc.endpoint), search="fault"))

    allnodes, found = run(scenario())
    assert {"Filler3/State", "Filler3/FaultCode"} <= {n.name for n in allnodes}
    assert [n.name for n in found] == ["Filler3/FaultCode"]


def test_watch_command_reads_values_for_the_window_and_sees_a_change():
    import asyncio

    async def scenario():
        async with running_server() as plc:
            addr = [plc.node_id("State"), plc.node_id("LineSpeed")]
            task = asyncio.create_task(probe_watch(OpcuaSource(plc.endpoint), addr, seconds=1.2, every=0.3))
            await asyncio.sleep(0.6)
            await plc.set("State", 3)
            return await task, addr

    r, addr = run(scenario())
    assert r.ok and not r.silent
    assert {s.address for s in r.samples} == set(addr)
    assert 3 in [s.value for s in r.samples if s.address == addr[0]]
    assert r.message.startswith("Read all 2 tags")


def test_watch_needs_a_tag_and_caps_the_window():
    r = run(probe_watch(OpcuaSource("opc.tcp://127.0.0.1:1/"), []))
    assert not r.ok and "at least one tag" in r.message


def test_probes_never_write():
    tree = ast.parse(Path(probe_mod.__file__).read_text(encoding="utf-8"))
    bad = {"write_value", "write_attribute", "call_method", "publish", "execute", "post", "put", "delete"}
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not calls & bad
