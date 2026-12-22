"""The collector is "connected" once the broker accepted its topics, not before."""
from __future__ import annotations

from types import SimpleNamespace

from collector.mqtt.client import ReadOnlyMqttClient
from collector.mqtt.config import BrokerConfig

OK, REFUSED = SimpleNamespace(is_failure=False), SimpleNamespace(is_failure=True)


def _client(*topics: str) -> tuple[ReadOnlyMqttClient, list]:
    c = ReadOnlyMqttClient(BrokerConfig(host="127.0.0.1", port=1883, client_id="t", tls=False))
    c._subs = list(topics)
    asked: list = []
    c._handle_connect(SimpleNamespace(subscribe=asked.append), None, None, OK)
    return c, asked


def test_not_connected_until_the_broker_accepts_the_topics():
    c, asked = _client("a/b", "c/d")
    assert asked == [[("a/b", 1), ("c/d", 1)]] and not c.connected.is_set()
    c._handle_subscribe(None, None, 1, [OK, OK])
    assert c.connected.is_set()


def test_a_broker_that_refuses_every_topic_is_not_connected():
    c, _ = _client("a/b", "c/d")
    c._handle_subscribe(None, None, 1, [REFUSED, REFUSED])
    assert not c.connected.is_set()


def test_one_accepted_topic_is_enough():
    c, _ = _client("a/b", "c/d")
    c._handle_subscribe(None, None, 1, [REFUSED, OK])
    assert c.connected.is_set()
