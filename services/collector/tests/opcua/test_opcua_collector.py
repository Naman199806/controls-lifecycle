"""OPC UA collector: tag values -> buffered samples, state tags -> state changes with reasons, poll and
subscribe modes against an in-process server, refusal when the session can write, reconnect + upload."""
from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import datetime, timezone
from uuid import UUID

import httpx
import pytest

pytest.importorskip("asyncua")

from collector.errors import CollectorConfigError  # noqa: E402
from collector.opcua.collector import OpcuaCollector  # noqa: E402
from collector.opcua.config import OpcuaConfig, StateMap, TagMap, parse_opcua_config  # noqa: E402
from collector.opcua.readonly import Reading  # noqa: E402
from collector.opcua.run import run_collector  # noqa: E402
from collector.opcua.states import StateRule  # noqa: E402
from collector.upload import LiveBuffer  # noqa: E402
from opcua_testserver import run, running_server  # noqa: E402

M1 = UUID("0190d0a8-6a1e-7c2b-9a3e-000000000001")
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
RULE = StateRule(running=(1,), stopped=(0,), idle=(2,), faulted=(3,))


def cfg_for(ns_prefix: str = "ns=2;s=", mode="subscribe", interval_ms=100) -> OpcuaConfig:
    return OpcuaConfig(
        endpoint="opc.tcp://127.0.0.1:1/", mode=mode, interval_ms=interval_ms,
        tags=(TagMap(f"{ns_prefix}Filler3.FillWeight", M1, "Fill weight", "g"),
              TagMap(f"{ns_prefix}Filler3.Recipe", M1, "Recipe")),
        states=(StateMap(f"{ns_prefix}Filler3.State", M1, RULE, reason_node_id=f"{ns_prefix}Filler3.FaultCode",
                         reasons={"F12": "Jam at infeed"}),))


def rd(nid, value, sec=0, good=True):
    return Reading(node_id=nid, value=value, ts=T0.replace(second=sec), good=good, status="Good")


@pytest.fixture
def buf(tmp_path):
    b = LiveBuffer(tmp_path / "live.sqlite3")
    yield b
    b.close()


def samples(buf):
    return [x for batch in iter(lambda: buf.next_samples(), []) for x in _take(buf, "samples", batch)]


def events(buf):
    return [x for batch in iter(lambda: buf.next_events(), []) for x in _take(buf, "events", batch)]


def _take(buf, table, batches):
    out = []
    for b in batches:
        out += b.items
        buf.remove(table, b.ids)
    return out


def test_numeric_tags_become_samples(buf):
    c = OpcuaCollector(cfg_for(), buf)
    c.handle("ns=2;s=Filler3.FillWeight", rd("ns=2;s=Filler3.FillWeight", 500.5))
    c.handle("ns=2;s=Filler3.FillWeight", rd("ns=2;s=Filler3.FillWeight", 500.5))     # same reading twice
    c.handle("ns=2;s=Filler3.FillWeight", rd("ns=2;s=Filler3.FillWeight", 501, sec=1))
    c.handle("ns=2;s=Filler3.Recipe", rd("ns=2;s=Filler3.Recipe", "SKU-500"))         # not numeric
    c.handle("ns=2;s=Filler3.FillWeight", rd("ns=2;s=Filler3.FillWeight", None, sec=2, good=False))
    c.handle("ns=2;s=Filler3.FillWeight", rd("ns=2;s=Filler3.FillWeight", float("nan"), sec=3))
    got = samples(buf)
    assert [(s["tag"], s["value"], s["unit"]) for s in got] == [("Fill weight", 500.5, "g"), ("Fill weight", 501.0, "g")]
    assert c.stats["samples"] == 2 and c.stats["not_numeric"] == 2 and c.stats["bad_status"] == 1


def test_state_changes_with_reason(buf):
    c = OpcuaCollector(cfg_for(), buf)
    st, fc = "ns=2;s=Filler3.State", "ns=2;s=Filler3.FaultCode"
    c.handle(st, rd(st, 1, 0))
    c.handle(st, rd(st, 1, 1))                         # no change: no event
    c.handle(fc, rd(fc, "F12", 2))
    c.handle(st, rd(st, 3, 2))
    c.handle(st, rd(st, 9, 3))                         # unknown code: keep the previous state
    c.handle(fc, rd(fc, "", 4))
    c.handle(st, rd(st, 1, 5))
    got = events(buf)
    assert [(e["state"], e["reason_code"], e["reason_text"]) for e in got] == [
        ("running", None, None), ("faulted", "F12", "Jam at infeed"), ("running", None, None)]
    assert c.stats["unknown_state"] == 1


def test_poll_mode_reads_the_server(buf):
    async def scenario():
        async with running_server() as plc:
            cfg = cfg_for(f"ns={plc.ns};s=", mode="poll")
            from collector.opcua.readonly import ReadOnlySession
            s = ReadOnlySession(plc.endpoint)
            await s.connect()
            try:
                c = OpcuaCollector(cfg, buf)
                await c.start(s)
                await c.poll_once(s)
                await plc.set("FillWeight", 503.0)
                await plc.set("FaultCode", "F12")
                await plc.set("State", 3)
                await c.poll_once(s)
            finally:
                await s.disconnect()
    run(scenario())
    assert [x["value"] for x in samples(buf)] == [500.0, 503.0]
    assert [(e["state"], e["reason_code"]) for e in events(buf)] == [("running", None), ("faulted", "F12")]


def test_collector_refuses_a_session_that_can_write(buf):
    async def scenario():
        async with running_server() as plc:
            await plc.make_writable("FillWeight")
            from collector.opcua.readonly import ReadOnlySession
            s = ReadOnlySession(plc.endpoint)
            await s.connect()
            try:
                with pytest.raises(CollectorConfigError, match="read-only user"):
                    await OpcuaCollector(cfg_for(f"ns={plc.ns};s="), buf).start(s)
                opted_out = dataclasses.replace(cfg_for(f"ns={plc.ns};s=", mode="poll"), allow_writable=True)
                c = OpcuaCollector(opted_out, buf)
                await c.start(s)                       # explicit opt-out is logged, not silent
                assert c.stats["writable_nodes"] == 1
            finally:
                await s.disconnect()
    run(scenario())


class Api:
    """Stands in for the API: records uploads; can be 'down' for the first N calls."""

    def __init__(self, down_for: int = 0):
        self.down_for = down_for
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down_for > 0:
            self.down_for -= 1
            raise httpx.ConnectError("offline")
        self.calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})


def test_run_loop_subscribes_buffers_and_uploads(tmp_path):
    api = Api()

    async def scenario():
        async with running_server() as plc:
            raw = {"api_url": "https://api.example.test", "api_key_env": "K", "state_dir": str(tmp_path),
                   "flush_interval_s": 0.1,
                   "opcua": {"endpoint": plc.endpoint, "interval_ms": 100,
                             "tags": [{"node_id": plc.node_id("FillWeight"), "machine_id": str(M1),
                                       "tag": "Fill weight", "unit": "g"}],
                             "states": [{"node_id": plc.node_id("State"), "machine_id": str(M1), "running": [1],
                                         "stopped": [0], "faulted": [3], "idle": [2],
                                         "reason_node_id": plc.node_id("FaultCode")}]}}
            cfg = parse_opcua_config(raw, base_dir=tmp_path)
            http = httpx.Client(base_url=cfg.api_url, transport=httpx.MockTransport(api))
            stop = asyncio.Event()
            task = asyncio.create_task(run_collector(cfg, http=http, stop=stop))
            await asyncio.sleep(1.0)
            await plc.set("FaultCode", "F7")
            await asyncio.sleep(0.3)
            await plc.set("State", 0)
            await plc.set("FillWeight", 498.0)
            for _ in range(60):
                if any(e["state"] == "stopped" for p, b in api.calls if p == "/collector/events" for e in b["events"]) \
                        and any(s["value"] == 498.0 for p, b in api.calls if p == "/collector/samples"
                                for s in b["samples"]):
                    break
                await asyncio.sleep(0.1)
            stop.set()
            await task
    run(scenario())
    evs = [e for p, b in api.calls if p == "/collector/events" for e in b["events"]]
    assert [(e["state"], e["reason_code"]) for e in evs] == [("running", None), ("stopped", "F7")]
    vals = [s["value"] for p, b in api.calls if p == "/collector/samples" for s in b["samples"]]
    assert vals[0] == 500.0 and 498.0 in vals
    assert all(b["source"] == "opcua" and b["machine_id"] == str(M1) for _, b in api.calls)


def test_run_loop_reconnects_and_keeps_data_while_api_is_down(tmp_path):
    api = Api(down_for=2)

    async def scenario():
        plc_cm = running_server()
        plc = await plc_cm.__aenter__()
        raw = {"api_url": "https://api.example.test", "api_key_env": "K", "state_dir": str(tmp_path),
               "flush_interval_s": 0.1,
               "opcua": {"endpoint": plc.endpoint, "mode": "poll", "interval_ms": 100,
                         "tags": [{"node_id": plc.node_id("LineSpeed"), "machine_id": str(M1), "tag": "Speed"}]}}
        cfg = parse_opcua_config(raw, base_dir=tmp_path)
        http = httpx.Client(base_url=cfg.api_url, transport=httpx.MockTransport(api))
        stop = asyncio.Event()
        stats: dict = {}
        task = asyncio.create_task(run_collector(cfg, http=http, stop=stop, reconnect_base_s=0.1, stats_out=stats,
                                                 backoff=lambda attempts: 0.2))
        await asyncio.sleep(0.8)
        await plc_cm.__aexit__(None, None, None)        # the PLC goes away
        await asyncio.sleep(0.8)
        assert stats["connected"] is False
        stop.set()
        await task
        return stats
    stats = run(scenario())
    assert stats["reconnects"] >= 1
    assert any(s["value"] == 120.0 for p, b in api.calls if p == "/collector/samples" for s in b["samples"])
