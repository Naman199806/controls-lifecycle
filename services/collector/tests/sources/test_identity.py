"""Brief 377: what OPC UA and MQTT say about themselves, plain text whatever is sent, and a heartbeat that carries it
without ever getting in the way of the values. Synthetic data only."""
from __future__ import annotations

import asyncio
import hashlib
from types import SimpleNamespace as N

import httpx

from collector.mapping.uplink import Uplink
from collector.mqtt.config import BrokerConfig
from collector.opcua.readonly import ReadOnlySession, Reading
from collector.sources.base import Source
from collector.sources.identity import MAX_TEXT, offered, text
from collector.sources.mqtt import VERSION_TOPIC, MqttSource
from collector.sources.opcua import OpcuaSource


def test_whatever_a_source_sends_is_shown_as_plain_short_text():
    assert text(b"Sample\x00\xff rest") == "Sample"
    assert text("a\r\n\tb\x07\u202ec") == "a bc"                        # control and bidi characters
    assert text("<script>alert(1)</script>") == "<script>alert(1)</script>"       # text, never run
    assert len(text("x" * 100_000)) == MAX_TEXT
    assert text({"a": 1}) == "" and text(None) == "" and text(b"\xff\xfe") != "\xff\xfe"
    assert offered(product="P", serial="", namespaces=["a", "a", ""], nodes=[]) == {"product": "P", "namespaces": ["a"]}


def test_opcua_reads_build_info_namespaces_and_the_certificate(monkeypatch):
    values = {"i=2263": "Sample Maker", "i=2261": "Sample Server", "i=2262": "urn:sample:product", "i=2264": "6.1",
              "i=2265": "900", "i=2255": ["http://opcfoundation.org/UA/", "urn:sample:line"]}

    async def read(self, ids):
        return [Reading(i, values.get(i), None, i in values, "Good") for i in ids]

    monkeypatch.setattr(ReadOnlySession, "read", read)
    session = ReadOnlySession("opc.tcp://127.0.0.1:1")
    session._c = N(security_policy=N(peer_certificate=b"sample certificate"))
    got = asyncio.run(OpcuaSource("opc.tcp://127.0.0.1:1", session=session).identify())
    assert got == {"manufacturer": "Sample Maker", "product": "Sample Server", "product_uri": "urn:sample:product",
                   "version": "6.1 build 900", "namespaces": ["urn:sample:line"],
                   "certificate": hashlib.sha256(b"sample certificate").hexdigest()}
    values.clear()                                                      # a server that gives nothing
    session._c = N(security_policy=N(peer_certificate=None))
    assert asyncio.run(OpcuaSource("x", session=session).identify()) == {}


def test_mqtt_gives_the_brokers_version_and_the_sparkplug_nodes():
    asked = []
    src = MqttSource(BrokerConfig(host="127.0.0.1", client_id="c"))
    src._client = N(ask=asked.append)
    src._nodes.add("Plant/Line1Edge")

    async def go():
        assert await src.identify() == {"nodes": ["Plant/Line1Edge"]}
        src.on_message(VERSION_TOPIC, b"mosquitto version 2.0.18")
        src.on_message("$SYS/broker/uptime", b"12")
        src._connection_changed(True, True)
        return await src.identify()

    assert asyncio.run(go()) == {"broker": "mosquitto version 2.0.18", "nodes": ["Plant/Line1Edge"]}
    assert asked == [VERSION_TOPIC]
    assert src._latest == {}                                            # the broker's own topics are not plant values


def test_a_broker_that_drops_us_for_asking_is_not_asked_again():
    asked = []
    src = MqttSource(BrokerConfig(host="127.0.0.1", client_id="c"))
    src._client = N(ask=asked.append)

    async def go():
        await src.identify()
        src._connection_changed(False, False)
        src._client = N(ask=asked.append)
        await src.identify()

    asyncio.run(go())
    assert asked == [VERSION_TOPIC]


def test_a_source_with_nothing_to_offer_says_nothing():
    class Plain(Source):
        async def connect(self): ...
        async def close(self): ...
        async def browse(self, path=None): return []
        async def read(self, addresses): return []

    assert asyncio.run(Plain().identify()) == {}


def test_an_older_api_still_takes_the_heartbeat():
    bodies = []

    def api(request: httpx.Request) -> httpx.Response:
        import json
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(422 if "identity" in body else 200)

    up = Uplink(httpx.Client(transport=httpx.MockTransport(api), base_url="http://api"), "c")
    up.send_health("up", buffered=0, identity={"product": "P"}, source_clock={"method": "none"})
    assert [("identity" in b, "source_clock" in b) for b in bodies] == [(True, True), (False, True)]
    up.send_health("up", buffered=0)
    assert "identity" not in bodies[-1]
