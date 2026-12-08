from __future__ import annotations

import pytest

from collector.errors import CollectorConfigError
from collector.mqtt.config import load_mqtt_config, normalize_state, parse_mqtt_config, subscriptions

M1 = "0193a000-0000-7000-8000-000000000001"
M2 = "0193a000-0000-7000-8000-000000000002"

BASE = {
    "api": {"api_url": "https://api.example.test", "api_key_env": "COLLECTOR_API_KEY"},
    "broker": {"host": "broker.plant.local", "port": 8883, "tls": True, "client_id": "cl-line1",
               "username": "collector-ro", "password_env": "MQTT_PASSWORD"},
    "json_topic": [
        {"topic": "plant/line1/filler/temperature", "machine_id": M1, "tag": "Filler temperature",
         "unit": "degC", "value_key": "v"},
        {"topic": "plant/line1/+/state", "machine_id": M2, "kind": "state", "value_key": "state",
         "reason_code_key": "reason", "states": {"3": "faulted"}},
    ],
    "sparkplug": [
        {"group_id": "SynthPlant", "edge_node_id": "Line1Edge", "device_id": "Filler", "machine_id": M1,
         "state_metric": "Status/State", "reason_code_metric": "Status/StopReason",
         "metrics": {"Process/Temperature": {"tag": "Filler temperature", "unit": "degC"}}},
    ],
}


def test_parses_full_config():
    cfg = parse_mqtt_config(BASE)
    assert cfg.broker.port == 8883 and cfg.broker.tls and cfg.broker.password_env == "MQTT_PASSWORD"
    assert cfg.api_url == "https://api.example.test"
    j0, j1 = cfg.json_topics
    assert (j0.kind, j0.tag, j0.unit, j0.value_key) == ("sample", "Filler temperature", "degC", "v")
    assert j1.kind == "state" and j1.states["3"] == "faulted" and j1.states["running"] == "running"
    sp = cfg.sparkplug[0]
    assert sp.metrics["Process/Temperature"].unit == "degC" and sp.state_metric == "Status/State"
    assert cfg.max_batch == 5000


def test_subscriptions_never_include_commands_or_host_state():
    subs = subscriptions(parse_mqtt_config(BASE))
    assert "plant/line1/filler/temperature" in subs and "plant/line1/+/state" in subs
    assert "spBv1.0/SynthPlant/NBIRTH/Line1Edge" in subs and "spBv1.0/SynthPlant/DDATA/Line1Edge/+" in subs
    assert not [s for s in subs if "CMD" in s or "STATE" in s or s.endswith("#")]


@pytest.mark.parametrize("mutate,needle", [
    (lambda r: r["broker"].update(password="hunter2"), "secrets must not be in the config file"),
    (lambda r: r["broker"].pop("host"), "broker.host is required"),
    (lambda r: r["broker"].update(tls=False), "tls"),
    (lambda r: r["json_topic"][0].update(machine_id="filler"), "machine_id must be a UUID"),
    (lambda r: r["json_topic"][0].update(topic="spBv1.0/G/NCMD/N"), "command"),
    (lambda r: r["json_topic"][0].update(topic="plant/#/x"), "wildcard"),
    (lambda r: r["json_topic"][1].update(states={"3": "exploded"}), "state must be one of"),
    (lambda r: r["sparkplug"][0].pop("group_id"), "group_id is required"),
    (lambda r: r.update(max_batch=9000), "max_batch"),
    (lambda r: r.update(surprise=1), "unknown keys"),
])
def test_rejects_bad_config(mutate, needle):
    import copy

    raw = copy.deepcopy(BASE)
    mutate(raw)
    with pytest.raises(CollectorConfigError) as e:
        parse_mqtt_config(raw)
    assert needle in str(e.value)


def test_insecure_broker_allowed_only_when_asked():
    import copy

    raw = copy.deepcopy(BASE)
    raw["broker"].update(tls=False, allow_insecure=True)
    assert parse_mqtt_config(raw).broker.tls is False


def test_load_from_toml(tmp_path):
    p = tmp_path / "mqtt.toml"
    p.write_text(f"""
[api]
api_url = "https://api.example.test"
api_key_env = "COLLECTOR_API_KEY"
[broker]
host = "127.0.0.1"
port = 1883
client_id = "t"
allow_insecure = true
[[sparkplug]]
group_id = "G"
edge_node_id = "N"
machine_id = "{M1}"
all_metrics = true
""", encoding="utf-8")
    cfg = load_mqtt_config(p)
    assert cfg.sparkplug[0].device_id is None and cfg.sparkplug[0].all_metrics


@pytest.mark.parametrize("raw,state", [
    ("RUNNING", "running"), (" Producing ", "running"), (True, "running"), (False, "stopped"),
    ("E-Stop", "faulted"), ("ALARM", "faulted"), ("starved", "idle"), (1.0, None), ("weird", None),
])
def test_default_state_rules(raw, state):
    assert normalize_state(raw, parse_mqtt_config(BASE).sparkplug[0].states) == state


def test_custom_numeric_states():
    states = parse_mqtt_config(BASE).json_topics[1].states
    assert normalize_state(3, states) == "faulted" and normalize_state(3.0, states) == "faulted"


def test_cli_check_prints_read_only_subscriptions(tmp_path, capsys):
    from collector.mqtt.__main__ import main

    p = tmp_path / "mqtt.toml"
    p.write_text(f"""
[api]
api_url = "https://api.example.test"
api_key_env = "COLLECTOR_API_KEY"
[broker]
host = "broker.plant.local"
client_id = "t"
[[sparkplug]]
group_id = "G"
edge_node_id = "N"
machine_id = "{M1}"
all_metrics = true
""", encoding="utf-8")
    assert main(["--config", str(p), "--check"]) == 0
    out = capsys.readouterr().out
    assert "spBv1.0/G/NBIRTH/N" in out and "CMD" not in out
    p.write_text("[broker]\npassword = 'x'\n", encoding="utf-8")
    assert main(["--config", str(p), "--check"]) == 2
