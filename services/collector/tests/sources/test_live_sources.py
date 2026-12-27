"""OPC UA (in-process test server) and MQTT / Sparkplug B (in-process broker) sources. Localhost only."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opcua"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mqtt"))

from collector.errors import CollectorConfigError  # noqa: E402
from collector.mqtt.config import BrokerConfig  # noqa: E402
from collector.sources import MqttSource, OpcuaSource  # noqa: E402


# ---- OPC UA -----------------------------------------------------------------------------------

def test_opcua_browse_read_subscribe():
    pytest.importorskip("asyncua")
    from opcua_testserver import run, running_server

    async def scenario():
        async with running_server() as plc:
            src = OpcuaSource(plc.endpoint)
            await src.connect()
            nodes = {n.name: n for n in await src.browse()}
            assert {"Filler3/State", "Filler3/FaultCode", "Filler3/LineSpeed"} <= set(nodes)
            assert nodes["Filler3/State"].address == plc.node_id("State")
            (st,) = await src.read([plc.node_id("State")])
            assert st.value == 1 and st.good
            got = []
            await src.subscribe([plc.node_id("State"), plc.node_id("FaultCode")], got.append, period_ms=50)
            await asyncio.sleep(0.4)
            await plc.set("State", 3)
            for _ in range(50):
                if any(v.value == 3 for v in got):
                    break
                await asyncio.sleep(0.05)
            await src.close()
            return got

    got = run(scenario())
    assert any(v.value == 3 for v in got)


def test_opcua_refuses_a_user_who_can_write():
    pytest.importorskip("asyncua")
    from opcua_testserver import run, running_server

    async def scenario():
        async with running_server() as plc:
            await plc.make_writable("State")
            src = OpcuaSource(plc.endpoint)
            await src.connect()
            try:
                with pytest.raises(CollectorConfigError, match="read-only user"):
                    await src.subscribe([plc.node_id("State")], lambda v: None)
            finally:
                await src.close()

    run(scenario())


# ---- MQTT ---------------------------------------------------------------------------------------

def _broker(port=1883):
    return BrokerConfig(host="127.0.0.1", client_id="synthetic-collector", port=port, tls=False)


def test_sparkplug_births_and_aliases_become_addresses():
    from mqtt_fixtures import filler_dbirth, metric, payload, topic

    src = MqttSource(_broker())
    vals = src.on_message(topic("DBIRTH", "Filler"), filler_dbirth(seq=1))
    assert "SynthPlant/Line1Edge/Filler/Status/State" in {v.address for v in vals}
    data = payload([metric(None, "FAULTED", alias=11), metric(None, 12, alias=13)], seq=2)
    out = src.on_message(topic("DDATA", "Filler"), data)
    assert {(v.address, v.value) for v in out} == {("SynthPlant/Line1Edge/Filler/Status/State", "FAULTED"),
                                                   ("SynthPlant/Line1Edge/Filler/Counts/Good", 12)}
    nodes = asyncio.run(src.browse())
    assert "SynthPlant/Line1Edge/Filler/Counts/Good" in [n.address for n in nodes]
    (latest,) = asyncio.run(src.read(["SynthPlant/Line1Edge/Filler/Status/State"]))
    assert latest.value == "FAULTED"


def test_plain_json_and_bare_values():
    src = MqttSource(_broker(), value_path="data.v", ts_path="data.t")
    (v,) = src.on_message("plant/line1/filler3/state", json.dumps({"data": {"v": 1, "t": "2026-12-01T06:00:00Z"}}).encode())
    assert (v.address, v.value, v.ts.isoformat()) == ("plant/line1/filler3/state", 1, "2026-12-01T06:00:00+00:00")
    (bare,) = src.on_message("plant/line1/filler3/good", b"1500")
    assert bare.value == 1500
    assert src.on_message("plant/x", b"\xff\xfe") == [] and src.on_message("plant/y", b'{"value": {"a": 1}}') == []


def test_mqtt_against_an_in_process_broker_never_publishes():
    pytest.importorskip("amqtt")
    from mqtt_fixtures import EdgeNode, InProcessBroker, Spy, nbirth, filler_dbirth, metric, payload, topic, wait_until

    broker = InProcessBroker().start()
    edge = spy = None
    try:
        spy = Spy(broker.port)
        src = MqttSource(_broker(broker.port), listen_seconds=0.3)
        got = []

        async def scenario():
            await src.connect()
            await src.subscribe(["SynthPlant/Line1Edge/Filler/Status/State"], got.append)
            edge_ = EdgeNode(broker.port)
            edge_.publish(topic("NBIRTH"), nbirth())
            edge_.publish(topic("DBIRTH", "Filler"), filler_dbirth(seq=1))
            edge_.publish(topic("DDATA", "Filler"), payload([metric(None, "STOPPED", alias=11)], seq=2))
            for _ in range(100):
                if any(v.value == "STOPPED" for v in got):
                    break
                await asyncio.sleep(0.05)
            nodes = await src.browse()
            await src.close()
            return edge_, nodes

        edge, nodes = asyncio.run(asyncio.wait_for(scenario(), 20))
        assert any(v.value == "STOPPED" for v in got)
        assert "SynthPlant/Line1Edge/Filler/Counts/Good" in {n.address for n in nodes}
        wait_until(lambda: len(spy.messages) >= len(edge.sent))
        assert sorted(t for t, _ in spy.messages) == sorted(edge.sent)   # only the edge node published
    finally:
        for x in (edge, spy):
            if x is not None:
                x.stop()
        broker.stop()


def test_a_node_that_announced_itself_before_we_connected_is_waited_for_and_never_asked():
    """Brief 358: its data carries only numbers instead of names. Say which node; publish nothing."""
    from mqtt_fixtures import filler_dbirth, metric, nbirth, payload, topic

    src = MqttSource(_broker())
    data = payload([metric(None, "FAULTED", alias=11)], seq=7)
    assert src.on_message(topic("DDATA", "Filler"), data) == [] and src._waiting_nodes() == ["SynthPlant/Line1Edge/Filler"]
    src.on_message(topic("DBIRTH", "Filler"), filler_dbirth(seq=8))
    assert src._waiting_nodes() == []
    src.on_message(topic("NBIRTH"), nbirth(seq=0))                     # a new session forgets the numbers
    src.on_message(topic("DDATA", "Filler"), data)
    assert src._waiting_nodes() == ["SynthPlant/Line1Edge/Filler"]
