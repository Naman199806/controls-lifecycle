"""MQTT topic discovery against a real broker. CI points PLANTKIT_MQTT_HOST/PORT at Mosquitto and then at EMQX (see
.github/workflows/plantkit-real-servers.yml). Locally, with neither set, an in-process broker (amqtt) stands in; with
neither available the tests skip."""
import asyncio
import os
import socket
import threading
import time

import paho.mqtt.client as paho
import pytest
from integrations.plantkit import MqttTarget, MqttUnreachable, WriteRefused, discover_topics, refused_filter
from integrations.plantkit.mqtt import SPARKPLUG_DISCOVERY


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def broker():
    host, port = os.environ.get("PLANTKIT_MQTT_HOST"), os.environ.get("PLANTKIT_MQTT_PORT")
    if host:
        yield host, int(port or 1883)
        return
    amqtt = pytest.importorskip("amqtt.broker")
    port = _free_port()
    loop = asyncio.new_event_loop()
    ready, box = threading.Event(), {}
    cfg = {"listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}"}},
           "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}}}

    def run():
        asyncio.set_event_loop(loop)
        box["b"] = amqtt.Broker(cfg, loop=loop)
        loop.run_until_complete(box["b"].start())
        ready.set()
        loop.run_forever()

    threading.Thread(target=run, daemon=True).start()
    assert ready.wait(15)
    yield "127.0.0.1", port
    asyncio.run_coroutine_threadsafe(box["b"].shutdown(), loop).result(10)
    loop.call_soon_threadsafe(loop.stop)


class Publisher:
    """The synthetic plant: the only thing in these tests that publishes. Repeats so discovery cannot miss a message."""

    def __init__(self, host, port, topics):
        self.c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id="synthetic-edge")
        self.c.connect(host, port)
        self.c.loop_start()
        self.topics, self.stop = topics, threading.Event()
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        while not self.stop.is_set():
            for t, p in self.topics.items():
                self.c.publish(t, p, qos=0)
            time.sleep(0.15)

    def close(self):
        self.stop.set()
        self.t.join(2)
        self.c.loop_stop()
        self.c.disconnect()


class Spy:
    def __init__(self, host, port):
        self.seen = []
        self.c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id="spy")
        self.c.on_message = lambda c, u, m: self.seen.append(m.topic)
        self.c.connect(host, port)
        self.c.subscribe("#", 0)
        self.c.loop_start()

    def close(self):
        self.c.loop_stop()
        self.c.disconnect()


TOPICS = {
    "spBv1.0/SynthPlant/NBIRTH/Line1Edge": b"\x08\x01",
    "spBv1.0/SynthPlant/DBIRTH/Line1Edge/Filler": b"\x08\x01",
    "spBv1.0/SynthPlant/DDATA/Line1Edge/Filler": b"\x08\x02",
    "plant/line1/filler/speed": b"120.5",
    "plant/line1/filler/state": b'{"state": "running"}',
}


def test_discovers_sparkplug_and_plain_topics_and_never_publishes(broker):
    spy, pub = Spy(*broker), None
    try:
        pub = Publisher(*broker, TOPICS)
        time.sleep(0.3)
        tags = discover_topics(MqttTarget(*broker), filters=(*SPARKPLUG_DISCOVERY, "plant/line1/#"), seconds=1.5)
    finally:
        if pub:
            pub.close()
        time.sleep(0.2)
        spy.close()
    got = {t.address: t.datatype for t in tags}
    assert got["spBv1.0/SynthPlant/DBIRTH/Line1Edge/Filler"] == "sparkplug"
    assert got["plant/line1/filler/speed"] == "number" and got["plant/line1/filler/state"] == "json"
    assert set(spy.seen) <= set(TOPICS), "only the synthetic plant published; the kit sent no application message"


def test_command_topics_and_bare_hash_are_refused_before_connecting():
    for f in ("#", "spBv1.0/+/NCMD/+", "spBv1.0/G/DCMD/N/D", "spBv1.0/STATE/#", "spBv1.0/#", "+/x/NCMD/n"):
        assert refused_filter(f), f
        with pytest.raises(WriteRefused):
            discover_topics(MqttTarget("127.0.0.1", 1), filters=(f,), seconds=0)
    assert refused_filter("plant/line1/#") is None and refused_filter("spBv1.0/G/NDATA/+") is None


def test_unreachable_broker_is_a_clear_error():
    with pytest.raises(MqttUnreachable):
        discover_topics(MqttTarget("127.0.0.1", _free_port()), seconds=0, connect_timeout=2)


def test_inner_client_cannot_publish():
    from integrations.plantkit.mqtt import _refuse
    with pytest.raises(WriteRefused):
        _refuse("t", b"x")
