"""Collector against an in-process broker (127.0.0.1 only) with synthetic Sparkplug and JSON publishers.

Also the read-only guarantee: the collector never PUBLISHes (so never NCMD / DCMD), sets no will
message, and its client object has no publish method at all.
"""
from __future__ import annotations

import json

import paho.mqtt.client as paho
import pytest

from collector.mqtt.client import ReadOnlyMqttClient
from collector.mqtt.collector import MqttCollector
from collector.mqtt.config import parse_mqtt_config
from collector.mqtt.errors import MqttReadOnlyViolation
from collector.mqtt.sparkplug import FLOAT, STRING
from mqtt_fixtures import (DEVICE, EdgeNode, InProcessBroker, Spy, filler_dbirth, metric, nbirth, payload, topic,
                           wait_until)

M1 = "0193a000-0000-7000-8000-000000000001"
M2 = "0193a000-0000-7000-8000-000000000002"


class MemoryUploader:
    def __init__(self):
        self.samples: list[tuple[str, dict]] = []
        self.events: list[tuple[str, dict]] = []

    def post_samples(self, machine_id, samples):
        self.samples += [(machine_id, s.as_json()) for s in samples]

    def post_events(self, machine_id, events):
        self.events += [(machine_id, e.as_json()) for e in events]


@pytest.fixture
def broker():
    b = InProcessBroker().start()
    yield b
    b.stop()


@pytest.fixture
def publish_calls(monkeypatch):
    """Record any call to paho's publish / will_set from anywhere in the process."""
    calls: list[tuple] = []
    real_publish, real_will = paho.Client.publish, paho.Client.will_set

    def spy_publish(self, topic_, *a, **k):
        calls.append(("publish", self._client_id, topic_))
        return real_publish(self, topic_, *a, **k)

    def spy_will(self, topic_, *a, **k):
        calls.append(("will_set", self._client_id, topic_))
        return real_will(self, topic_, *a, **k)

    monkeypatch.setattr(paho.Client, "publish", spy_publish)
    monkeypatch.setattr(paho.Client, "will_set", spy_will)
    return calls


def config(port):
    return parse_mqtt_config({
        "api": {"api_url": "https://api.example.test", "api_key_env": "K"},
        "broker": {"host": "127.0.0.1", "port": port, "client_id": "cl-collector-test", "allow_insecure": True},
        "json_topic": [{"topic": "plant/line1/press/pressure", "machine_id": M2, "tag": "Press pressure",
                        "unit": "bar", "value_key": "v"}],
        "sparkplug": [{"group_id": "SynthPlant", "edge_node_id": "Line1Edge", "device_id": DEVICE, "machine_id": M1,
                       "state_metric": "Status/State", "reason_code_metric": "Status/StopReason",
                       "metrics": {"Process/Temperature": {"tag": "Filler temperature", "unit": "degC"}}}],
    })


def test_end_to_end_through_broker_and_never_publishes(broker, publish_calls):
    spy = Spy(broker.port)
    up = MemoryUploader()
    col = MqttCollector(config(broker.port), up)
    col.start()
    assert wait_until(lambda: col.connected)
    edge = EdgeNode(broker.port)
    try:
        edge.publish(topic("NBIRTH"), nbirth(seq=0))
        edge.publish(topic("DBIRTH", DEVICE), filler_dbirth(seq=1))
        edge.publish(topic("DDATA", DEVICE), payload(
            [metric(None, 22.0, FLOAT, alias=10), metric(None, "JAM", STRING, alias=12),
             metric(None, "STOPPED", STRING, alias=11)], seq=2))
        edge.publish("plant/line1/press/pressure", json.dumps({"v": 4.5}).encode())
        assert wait_until(lambda: col.mapper.stats.messages >= 4)
        col.flush()
    finally:
        col.stop()
        edge.stop()
    spy.stop()

    assert [s["value"] for m, s in up.samples if m == M1] == [21.5, 22.0]
    assert [(s["tag"], s["value"]) for m, s in up.samples if m == M2] == [("Press pressure", 4.5)]
    assert [(e["state"], e["reason_code"]) for _, e in up.events] == [("running", None), ("stopped", "JAM")]

    # Read-only: only the synthetic edge node published; nothing from the collector, no will, no commands.
    assert {c[1] for c in publish_calls} == {b"synthetic-edge"}
    assert not [c for c in publish_calls if c[0] == "will_set"]
    assert sorted(t for t, _ in spy.messages) == sorted(edge.sent)
    assert not [t for t, _ in spy.messages if "/NCMD/" in t or "/DCMD/" in t or "/STATE/" in t]


def test_client_object_cannot_publish(broker):
    c = ReadOnlyMqttClient(config(broker.port).broker)
    assert not hasattr(c, "publish") and not hasattr(c, "will_set")
    with pytest.raises(MqttReadOnlyViolation):
        c._paho.publish("spBv1.0/SynthPlant/NCMD/Line1Edge", b"x")   # even the inner client refuses
    with pytest.raises(MqttReadOnlyViolation):
        c._paho.will_set("x/y", b"bye")


def test_refuses_command_subscriptions(broker):
    c = ReadOnlyMqttClient(config(broker.port).broker)
    with pytest.raises(MqttReadOnlyViolation):
        c.start(["spBv1.0/SynthPlant/NCMD/Line1Edge"], lambda t, p: None)


def test_reconnect_waits_for_rebirth(broker):
    """After the collector restarts it has no aliases: DATA is dropped until the edge sends a new birth."""
    up = MemoryUploader()
    col = MqttCollector(config(broker.port), up)
    col.start()
    assert wait_until(lambda: col.connected)
    edge = EdgeNode(broker.port)
    try:
        edge.publish(topic("DDATA", DEVICE), payload([metric(None, 22.0, FLOAT, alias=10)], seq=7))
        assert wait_until(lambda: col.mapper.stats.awaiting_birth == 1)
        edge.publish(topic("NBIRTH"), nbirth(seq=0, bdseq=2))
        edge.publish(topic("DBIRTH", DEVICE), filler_dbirth(seq=1, temp=20.0))
        assert wait_until(lambda: col.mapper.stats.messages >= 3)
        col.flush()
    finally:
        col.stop()
        edge.stop()
    assert [s["value"] for _, s in up.samples] == [20.0]
