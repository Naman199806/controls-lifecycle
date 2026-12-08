"""OPC UA collector config: one TOML file, no secrets in it, every mapped node validated up front."""
from __future__ import annotations

from pathlib import Path

import pytest

from collector.errors import CollectorConfigError
from collector.opcua.config import load_opcua_config, parse_opcua_config

M1 = "0190d0a8-6a1e-7c2b-9a3e-000000000001"
M2 = "0190d0a8-6a1e-7c2b-9a3e-000000000002"


def raw(**opcua):
    base = {
        "endpoint": "opc.tcp://127.0.0.1:4840",
        "tags": [{"node_id": "ns=2;s=Filler3.FillWeight", "machine_id": M1, "tag": "Fill weight", "unit": "g"}],
        "states": [{"node_id": "ns=2;s=Filler3.State", "machine_id": M1, "running": [1], "stopped": [0],
                    "faulted": [3, 4], "idle": [2], "reason_node_id": "ns=2;s=Filler3.FaultCode",
                    "reasons": {"12": "Jam at infeed"}}],
    }
    base.update(opcua)
    return {"api_url": "https://api.example.test", "api_key_env": "COLLECTOR_API_KEY", "opcua": base}


def test_parses_a_full_config(tmp_path):
    cfg = parse_opcua_config(raw(), base_dir=tmp_path)
    o = cfg.opcua
    assert o.endpoint == "opc.tcp://127.0.0.1:4840" and o.mode == "subscribe" and o.interval_ms == 1000
    assert o.username is None and o.security == "None" and o.allow_writable is False
    assert o.tags[0].tag == "Fill weight" and o.tags[0].unit == "g" and str(o.tags[0].machine_id) == M1
    st = o.states[0]
    assert st.rule.faulted == (3, 4) and st.reason_node_id == "ns=2;s=Filler3.FaultCode"
    assert st.reasons == {"12": "Jam at infeed"}
    assert cfg.state_dir == tmp_path / "opcua-state"
    assert cfg.buffer_path == tmp_path / "opcua-state" / "live.sqlite3"
    assert {str(m) for m in o.machine_ids} == {M1}


def test_loads_from_file(tmp_path):
    p = tmp_path / "opcua.toml"
    p.write_text(f"""
api_url = "https://api.example.test"
api_key_env = "COLLECTOR_API_KEY"

[opcua]
endpoint = "opc.tcp://plc.plant.local:4840"
mode = "poll"
interval_ms = 500

[[opcua.tags]]
node_id = "ns=2;s=Press.Temp"
machine_id = "{M2}"
tag = "Barrel temp"
unit = "degC"
""", encoding="utf-8")
    cfg = load_opcua_config(p)
    assert cfg.opcua.mode == "poll" and cfg.opcua.interval_ms == 500 and cfg.opcua.states == ()


@pytest.mark.parametrize("change, needle", [
    ({"endpoint": "http://plc:4840"}, "opc.tcp://"),
    ({"mode": "write"}, "mode"),
    ({"interval_ms": 10}, "interval_ms"),
    ({"tags": [], "states": []}, "at least one"),
    ({"tags": [{"node_id": "ns=2;s=A", "machine_id": "nope", "tag": "A"}]}, "machine_id"),
    ({"tags": [{"node_id": "", "machine_id": M1, "tag": "A"}]}, "node_id"),
    ({"tags": [{"node_id": "ns=2;s=A", "machine_id": M1, "tag": ""}]}, "tag"),
    ({"tags": [{"node_id": "ns=2;s=A", "machine_id": M1, "tag": "A"},
               {"node_id": "ns=2;s=B", "machine_id": M1, "tag": "A"}]}, "duplicate tag"),
    ({"tags": [{"node_id": "ns=2;s=A", "machine_id": M1, "tag": "A", "colour": "red"}]}, "unknown"),
    ({"states": [{"node_id": "ns=2;s=S", "machine_id": M1, "running": [1], "stopped": [1]}]}, "more than one"),
    ({"password": "hunter2"}, "secrets"),
    ({"username": "reader"}, "password_env"),
    ({"security": "Basic256Sha256,SignAndEncrypt"}, "certificate"),
    ({"write_enabled": True}, "unknown"),
])
def test_rejects_bad_config(tmp_path, change, needle):
    with pytest.raises(CollectorConfigError) as e:
        parse_opcua_config(raw(**change), base_dir=tmp_path)
    assert needle in str(e.value)


def test_secret_at_top_level_is_rejected(tmp_path):
    r = raw()
    r["api_key"] = "abc"
    with pytest.raises(CollectorConfigError, match="secrets"):
        parse_opcua_config(r, base_dir=tmp_path)


def test_password_comes_from_env_only(tmp_path):
    cfg = parse_opcua_config(raw(username="reader", password_env="OPCUA_PASSWORD"), base_dir=tmp_path)
    assert cfg.opcua.username == "reader"
    assert cfg.opcua.password({"OPCUA_PASSWORD": "s3cret"}) == "s3cret"
    with pytest.raises(CollectorConfigError, match="OPCUA_PASSWORD"):
        cfg.opcua.password({})


def test_example_config_in_docs_parses(tmp_path):
    """The TOML example in docs/integrations/opcua.md is a working config."""
    doc = Path(__file__).resolve().parents[4] / "docs" / "integrations" / "opcua.md"
    block = doc.read_text(encoding="utf-8").split("```toml\n", 1)[1].split("```", 1)[0]
    p = tmp_path / "opcua.toml"
    p.write_text(block, encoding="utf-8")
    cfg = load_opcua_config(p)
    assert cfg.opcua.tags and cfg.opcua.states and cfg.opcua.username is None
