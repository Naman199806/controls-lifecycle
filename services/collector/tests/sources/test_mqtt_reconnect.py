"""Brief 336: MQTT keeps what the broker held for us, and Sparkplug's historical values keep their own time.
Synthetic topics and values only."""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mqtt"))

from mqtt_fixtures import filler_dbirth, metric, payload, topic  # noqa: E402

from collector.mqtt.client import ReadOnlyMqttClient  # noqa: E402
from collector.mqtt.config import BrokerConfig  # noqa: E402
from collector.sources import MqttSource  # noqa: E402
from collector.sources.mqtt import REORDER_MESSAGES  # noqa: E402

STATE = "SynthPlant/Line1Edge/Filler/Status/State"
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def broker(**kw):
    return BrokerConfig(host="127.0.0.1", client_id="synthetic-collector", port=1883, tls=False, **kw)


def test_the_session_is_persistent_unless_switched_off():
    assert ReadOnlyMqttClient(broker())._paho._clean_session is False
    assert ReadOnlyMqttClient(broker(persistent_session=False))._paho._clean_session is True


def test_what_arrives_before_the_subscription_is_not_lost():
    async def scenario():
        src = MqttSource(broker())
        src._connection_changed(True, True, T0)          # the broker kept our session: this was queued for us
        for i in range(3):
            src.on_message("synthetic/line1/count", b'{"value": %d, "ts": "2026-12-01T06:00:0%dZ"}' % (i, i))
        got = []
        await src.subscribe(["synthetic/line1/count"], got.append)
        await asyncio.sleep(0)
        return got

    assert [v.value for v in asyncio.run(scenario())] == [0, 1, 2]


def test_historical_metrics_are_delivered_with_their_time_and_do_not_become_current():
    src = MqttSource(broker())
    src.on_message(topic("DBIRTH", "Filler"), filler_dbirth(seq=1))
    newest = src._latest[STATE]
    old = metric(None, "STOPPED", alias=11, ts_ms=int(T0.timestamp() * 1000), historical=True)
    (v,) = src.on_message(topic("DDATA", "Filler"), payload([old], seq=2))
    assert (v.address, v.value, v.ts) == (STATE, "STOPPED", T0)
    assert src._latest[STATE] == newest


def test_a_historical_metric_without_its_own_time_is_not_used():
    src = MqttSource(broker())
    src.on_message(topic("DBIRTH", "Filler"), filler_dbirth(seq=1))
    out = src.on_message(topic("DDATA", "Filler"),
                         payload([metric(None, "STOPPED", alias=11, historical=True)], seq=2))
    assert out == []


def test_a_new_session_is_a_gap_and_a_kept_one_is_not():
    async def scenario(session_present):
        src = MqttSource(broker())
        src._connection_changed(False, False, T0)
        src._connection_changed(True, session_present, T0 + timedelta(minutes=2))
        return src.take_gaps()

    assert asyncio.run(scenario(True)) == []
    (g,) = asyncio.run(scenario(False))
    assert (g.start, g.end) == (T0, T0 + timedelta(minutes=2)) and "session" in g.reason


def numbered(src, *seqs):
    src.on_message(topic("DBIRTH", "Filler"), filler_dbirth(seq=1))
    for seq in seqs:
        src.on_message(topic("DDATA", "Filler"), payload([metric(None, "A", alias=11)], seq=seq))
    return src.take_gaps()


def test_a_missing_sparkplug_sequence_number_is_a_gap_once_the_reorder_window_has_passed():
    src = MqttSource(broker())
    assert numbered(src, 2, 4) == []                          # 3 may only be late
    for seq in range(5, 5 + REORDER_MESSAGES):
        src.on_message(topic("DDATA", "Filler"), payload([metric(None, "A", alias=11)], seq=seq))
    assert len(src.take_gaps()) == 1


def test_a_late_or_repeated_sparkplug_message_is_not_a_gap():
    src = MqttSource(broker())
    assert numbered(src, 2, 4, 3, 3, 5, *range(6, 8 + REORDER_MESSAGES)) == []


def test_a_first_connect_replays_nothing_seen_before_the_map_was_chosen():
    async def scenario():
        src = MqttSource(broker())
        src._connection_changed(True, False, T0)
        src.on_message("synthetic/line1/count", b'{"value": 1, "ts": "2026-12-01T06:00:00Z"}')
        got = []
        await src.subscribe(["synthetic/line1/count"], got.append)
        await asyncio.sleep(0)
        return got

    assert asyncio.run(scenario()) == []


def test_a_gap_is_placed_by_the_publishers_clock_and_ends_at_its_next_message():
    async def scenario():
        src = MqttSource(broker())
        src._connection_changed(True, False, T0)
        _v, gaps = await src.catch_up(["synthetic/line1/count"], {"synthetic/line1/count": T0}, T0, resumed=False)
        assert gaps == [] and src.take_gaps() == []          # nothing newer yet: its end is not known
        src.on_message("synthetic/line1/count", b'{"value": 9, "ts": "%s"}' % (T0 + timedelta(minutes=4)).isoformat().encode())
        return src.take_gaps()

    (g,) = asyncio.run(scenario())
    assert (g.start, g.end) == (T0, T0 + timedelta(minutes=4)) and g.addresses == ("synthetic/line1/count",)

