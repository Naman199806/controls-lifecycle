"""Message -> samples / state events, without a broker (Sparkplug sessions, JSON topics)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from collector.mqtt.config import parse_mqtt_config
from collector.mqtt.mapper import LiveMapper
from collector.mqtt.sparkplug import DOUBLE, FLOAT, STRING
from mqtt_fixtures import DEVICE, T0_MS, filler_dbirth, metric, nbirth, ndeath, payload, topic

M1 = "0193a000-0000-7000-8000-000000000001"
M2 = "0193a000-0000-7000-8000-000000000002"
NOW = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)
T0 = datetime.fromtimestamp(T0_MS / 1000, tz=timezone.utc)

RAW = {
    "api": {"api_url": "https://api.example.test", "api_key_env": "K"},
    "broker": {"host": "127.0.0.1", "client_id": "t", "allow_insecure": True},
    "json_topic": [
        {"topic": "plant/line1/press/temperature", "machine_id": M2, "tag": "Press temperature",
         "unit": "degC", "value_key": "data.value", "ts_key": "ts"},
        {"topic": "plant/line1/press/pressure", "machine_id": M2, "tag": "Press pressure", "unit": "bar"},
        {"topic": "plant/line1/+/state", "machine_id": M2, "kind": "state", "value_key": "state",
         "reason_code_key": "reason", "reason_text_key": "text", "states": {"3": "faulted"}},
    ],
    "sparkplug": [
        {"group_id": "SynthPlant", "edge_node_id": "Line1Edge", "device_id": DEVICE, "machine_id": M1,
         "state_metric": "Status/State", "reason_code_metric": "Status/StopReason",
         "metrics": {"Process/Temperature": {"tag": "Filler temperature", "unit": "degC"}}},
    ],
}


@pytest.fixture
def mapper():
    return LiveMapper(parse_mqtt_config(RAW), clock=lambda: NOW)


def samples(out, machine=None):
    return [o.item for o in out if o.kind == "sample" and (machine is None or o.machine_id == machine)]


def events(out, machine=None):
    return [o.item for o in out if o.kind == "event" and (machine is None or o.machine_id == machine)]


def birth(mapper, seq0=0):
    mapper.handle(topic("NBIRTH"), nbirth(seq=seq0))
    return mapper.handle(topic("DBIRTH", DEVICE), filler_dbirth(seq=(seq0 + 1) % 256))


# ---- Sparkplug --------------------------------------------------------------------------------

def test_birth_gives_current_values_and_initial_state(mapper):
    out = birth(mapper)
    (s,) = samples(out, M1)                    # only mapped metrics become samples
    assert (s.tag, s.value, s.unit, s.ts) == ("Filler temperature", 21.5, "degC", T0)
    (e,) = events(out, M1)
    assert (e.state, e.ts, e.reason_code) == ("running", T0, None)


def test_data_by_alias_after_birth(mapper):
    birth(mapper)
    out = mapper.handle(topic("DDATA", DEVICE), payload(
        [metric(None, 23.0, FLOAT, alias=10, ts_ms=T0_MS + 1000),
         metric(None, "JAM", STRING, alias=12), metric(None, "STOPPED", STRING, alias=11)], seq=2))
    assert [x.value for x in samples(out)] == [23.0]
    (e,) = events(out)
    assert (e.state, e.reason_code) == ("stopped", "JAM")    # reason in the same message is attached
    assert mapper.stats.seq_gaps == 0


def test_state_event_only_on_change(mapper):
    birth(mapper)
    out = mapper.handle(topic("DDATA", DEVICE), payload([metric(None, "RUNNING", STRING, alias=11)], seq=2))
    assert events(out) == []


def test_data_before_birth_is_dropped_and_counted(mapper):
    out = mapper.handle(topic("DDATA", DEVICE), payload([metric(None, 23.0, FLOAT, alias=10)], seq=5))
    assert out == [] and mapper.stats.awaiting_birth == 1


def test_sequence_gap_is_counted_and_processing_continues(mapper):
    birth(mapper)
    out = mapper.handle(topic("DDATA", DEVICE), payload([metric(None, 24.0, FLOAT, alias=10)], seq=9))
    assert mapper.stats.seq_gaps == 1 and [x.value for x in samples(out)] == [24.0]
    mapper.handle(topic("DDATA", DEVICE), payload([metric(None, 24.5, FLOAT, alias=10)], seq=10))
    assert mapper.stats.seq_gaps == 1                       # resynchronised on the new seq


def test_sequence_wraps_at_256(mapper):
    birth(mapper, seq0=254)                                   # NBIRTH 254, DBIRTH 255
    mapper.handle(topic("DDATA", DEVICE), payload([metric(None, 1.0, FLOAT, alias=10)], seq=0))
    assert mapper.stats.seq_gaps == 0


def test_rebirth_replaces_aliases(mapper):
    birth(mapper)
    mapper.handle(topic("NBIRTH"), nbirth(seq=0, bdseq=2))   # node rebirth: old aliases are gone
    out = mapper.handle(topic("DDATA", DEVICE), payload([metric(None, 30.0, FLOAT, alias=10)], seq=1))
    assert samples(out) == [] and mapper.stats.awaiting_birth == 1     # device not reborn yet
    mapper.handle(topic("DBIRTH", DEVICE), payload([metric("Process/Temperature", 25.0, FLOAT, alias=77)], seq=2))
    out = mapper.handle(topic("DDATA", DEVICE), payload([metric(None, 26.0, FLOAT, alias=77)], seq=3))
    assert [x.value for x in samples(out)] == [26.0]
    out = mapper.handle(topic("DDATA", DEVICE), payload([metric(None, 27.0, FLOAT, alias=10)], seq=4))
    assert samples(out) == [] and mapper.stats.unknown_alias == 1      # alias from the old session
    assert mapper.stats.seq_gaps == 0


def test_death_with_matching_bdseq_takes_node_offline(mapper):
    birth(mapper)
    mapper.handle(topic("NDEATH"), ndeath(bdseq=99))          # stale death from an older session
    assert mapper.node_online("SynthPlant", "Line1Edge")
    mapper.handle(topic("NDEATH"), ndeath(bdseq=1))
    assert not mapper.node_online("SynthPlant", "Line1Edge")
    out = mapper.handle(topic("DDATA", DEVICE), payload([metric(None, 1.0, FLOAT, alias=10)], seq=2))
    assert out == [] and mapper.stats.awaiting_birth == 1


def test_commands_are_ignored(mapper):
    birth(mapper)
    assert mapper.handle(topic("DCMD", DEVICE), payload([metric("Process/Temperature", 99.0, DOUBLE)], seq=None)) == []
    assert mapper.handle(topic("NCMD"), payload([metric("Node Control/Rebirth", True)], seq=None)) == []


def test_unmapped_device_is_ignored(mapper):
    mapper.handle(topic("NBIRTH"), nbirth())
    out = mapper.handle(topic("DBIRTH", "Capper"), payload([metric("Process/Temperature", 1.0, FLOAT)], seq=1))
    assert out == []


def test_all_metrics_mode_uses_metric_names_and_skips_strings():
    raw = dict(RAW, json_topic=[], sparkplug=[{"group_id": "SynthPlant", "edge_node_id": "Line1Edge",
                                                "machine_id": M1, "all_metrics": True}])
    m = LiveMapper(parse_mqtt_config(raw), clock=lambda: NOW)
    out = m.handle(topic("NBIRTH"), nbirth(extra=[metric("Line/Speed", 120.0, DOUBLE), metric("Line/Mode", "AUTO")]))
    # bdSeq and Node Control/* are Sparkplug session metrics, not process values
    assert {(x.tag, x.value) for x in samples(out)} == {("Line/Speed", 120.0)}


def test_garbage_payload_is_counted(mapper):
    assert mapper.handle(topic("NBIRTH"), b"\xff\xff\xff") == [] and mapper.stats.invalid == 1


# ---- JSON topics ------------------------------------------------------------------------------

def test_json_sample_with_path_and_ts(mapper):
    out = mapper.handle("plant/line1/press/temperature",
                        json.dumps({"data": {"value": 81.5}, "ts": "2026-12-07T07:59:00Z"}).encode())
    (s,) = samples(out, M2)
    assert (s.tag, s.value, s.unit, s.ts) == ("Press temperature", 81.5, "degC", NOW - timedelta(minutes=1))


def test_json_bare_number_uses_receive_time(mapper):
    (s,) = samples(mapper.handle("plant/line1/press/pressure", b"4.25"))
    assert (s.value, s.ts) == (4.25, NOW)


def test_json_epoch_millis(mapper):
    out = mapper.handle("plant/line1/press/temperature", json.dumps({"data": {"value": 1}, "ts": T0_MS}).encode())
    assert samples(out)[0].ts == T0


def test_json_state_with_wildcard_and_reason(mapper):
    out = mapper.handle("plant/line1/press/state", json.dumps({"state": 3, "reason": "E104", "text": "Overload"}).encode())
    (e,) = events(out, M2)
    assert (e.state, e.reason_code, e.reason_text, e.ts) == ("faulted", "E104", "Overload", NOW)
    assert events(mapper.handle("plant/line1/press/state", b'{"state": 3}')) == []
    (e,) = events(mapper.handle("plant/line1/press/state", b'{"state": "running"}'))
    assert e.state == "running" and e.reason_code is None


@pytest.mark.parametrize("body", [b"not json", b'{"data": {"value": "hot"}}', b'{"data": {}}', b"NaN"])
def test_json_bad_values_are_skipped(mapper, body):
    assert mapper.handle("plant/line1/press/temperature", body) == []
    assert mapper.stats.invalid + mapper.stats.non_numeric == 1


def test_unknown_state_value_is_counted(mapper):
    assert mapper.handle("plant/line1/press/state", b'{"state": "dancing"}') == []
    assert mapper.stats.unknown_state == 1


def test_samples_serialise_to_upload_shape(mapper):
    (s,) = samples(mapper.handle("plant/line1/press/pressure", b"4.25"))
    assert s.as_json() == {"tag": "Press pressure", "ts": "2026-12-07T08:00:00Z", "value": 4.25, "unit": "bar"}
    (e,) = events(mapper.handle("plant/line1/press/state", b'{"state": "stopped", "reason": "R1"}'))
    assert e.as_json() == {"kind": "state", "state": "stopped", "ts": "2026-12-07T08:00:00Z",
                           "reason_code": "R1", "reason_text": None}
