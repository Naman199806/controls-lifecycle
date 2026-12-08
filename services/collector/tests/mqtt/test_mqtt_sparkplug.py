from __future__ import annotations

import math
from datetime import datetime, timezone

import pytest

from collector.mqtt.errors import MqttPayloadError
from collector.mqtt.sparkplug import (DOUBLE, FLOAT, INT8, INT16, INT32, INT64, STRING, as_number, decode,
                                      parse_topic)
from mqtt_fixtures import T0_MS, metric, payload


def test_parse_node_and_device_topics():
    t = parse_topic("spBv1.0/SynthPlant/NDATA/Line1Edge")
    assert (t.group_id, t.message_type, t.edge_node_id, t.device_id) == ("SynthPlant", "NDATA", "Line1Edge", None)
    t = parse_topic("spBv1.0/SynthPlant/DDATA/Line1Edge/Filler")
    assert t.device_id == "Filler" and t.node_key == ("SynthPlant", "Line1Edge")


@pytest.mark.parametrize("bad", [
    "spBv1.0/G/NDATA",                       # too short
    "spBv1.0/G/DDATA/N",                     # device message without device
    "spBv1.0/G/NDATA/N/D",                   # node message with device
    "spBv1.0/G/XDATA/N",                     # unknown type
    "spBv1.0/STATE/host",                    # host STATE, not edge data
    "spAv1.0/G/NDATA/N",                     # other namespace
    "plant/line1/temp",
])
def test_parse_rejects_non_sparkplug_topics(bad):
    assert parse_topic(bad) is None


def test_decode_values_timestamps_and_seq():
    data = payload([metric("T", 21.5, FLOAT, ts_ms=T0_MS + 500), metric("P", 3.25, DOUBLE),
                    metric("S", "RUNNING", STRING), metric("B", True), metric("N", None, DOUBLE)], seq=7)
    p = decode(data)
    assert p.seq == 7 and p.timestamp == datetime.fromtimestamp(T0_MS / 1000, tz=timezone.utc)
    by = {m.name: m for m in p.metrics}
    assert by["T"].value == 21.5 and by["T"].timestamp.microsecond == 500_000
    assert by["P"].value == 3.25 and by["S"].value == "RUNNING" and by["B"].value is True
    assert by["N"].is_null and by["N"].value is None and by["P"].timestamp is None


@pytest.mark.parametrize("dt,v", [(INT8, -5), (INT16, -300), (INT32, -70000), (INT64, -9_000_000_000)])
def test_signed_integers_are_two_complement(dt, v):
    assert decode(payload([metric("x", v, dt)], seq=0)).metrics[0].value == v


def test_alias_only_metric_has_no_name():
    m = decode(payload([metric(None, 1.0, DOUBLE, alias=42)], seq=1)).metrics[0]
    assert m.name is None and m.alias == 42


def test_garbage_is_a_typed_error():
    with pytest.raises(MqttPayloadError) as e:
        decode(b"\xff\xff\xff\xff\xff")
    assert e.value.code == "COLLECTOR_MQTT_PAYLOAD_INVALID"


def test_as_number():
    assert as_number(True) == 1.0 and as_number(3) == 3.0 and as_number(2.5) == 2.5
    assert as_number("3") is None and as_number(math.nan) is None and as_number(None) is None
