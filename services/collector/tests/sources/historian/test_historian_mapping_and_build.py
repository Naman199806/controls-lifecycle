"""Tag suggestions from historian names and metadata, and building a reader from config (secrets by env name only)."""
from __future__ import annotations

import httpx
import pytest

from collector.errors import CollectorConfigError
from collector.sources.historian import (CanaryHistory, HistorianTag, IgnitionGatewayHistory, InfluxHistory, PiHistory, build_history,
                                         suggest_historian_mappings)
from collector.sources.historian.mapping import split_name, tag_records


def T(name, desc=None, dtype=None, units=None):
    return HistorianTag(address=f"addr:{name}", name=name, description=desc, units=units, data_type=dtype)


def test_names_split_into_machine_and_leaf():
    assert split_name("Filler3.State") == ("Filler3", "State")
    assert split_name("Plant.Line1.Filler3.GoodCount") == ("Filler3", "GoodCount")
    assert split_name("[default]Line1/Packer/Running") == ("Packer", "Running")
    assert split_name("Lonely") == ("", "Lonely")
    assert split_name("") == ("", "")


def test_roles_are_suggested_with_evidence_and_never_picked_by_ai():
    tags = [T("Filler.Running", "Machine running", "Digital"), T("Filler.GoodCount", "Good parts", "Int32", "parts"),
            T("Filler.FaultCode", "Active fault", "Int32"), T("Filler.EStop", "Emergency stop pressed", "Digital"),
            T("Filler.Temperature", "Barrel temperature", "Float32", "degC"),
            T("Packer.Running", None, "Digital"), T("Packer.GoodParts", None, "Int32")]
    s = suggest_historian_mappings(tags, machines=[{"id": "m1", "name": "Filler"}])
    by = {m.machine: m for m in s.machines}
    assert by["Filler"].machine_id == "m1"
    assert by["Filler"].best("run_state").address == "addr:Filler.Running"
    assert by["Filler"].best("good_count").address == "addr:Filler.GoodCount"
    assert by["Filler"].best("fault_code").address == "addr:Filler.FaultCode"
    assert by["Filler"].best("e_stop").address == "addr:Filler.EStop"
    assert all(c.address != "addr:Filler.Temperature" for roles in by["Filler"].roles.values() for c in roles)
    assert by["Filler"].best("good_count").evidence                                  # every suggestion shows why
    assert by["Packer"].best("run_state") is not None and by["Packer"].best("good_count") is not None


def test_a_tag_without_a_machine_is_kept_apart_not_lost():
    recs = tag_records([T("Running", None, "Digital")])
    assert recs[0].machine.startswith("(no machine") and recs[0].name == "Running"


def test_unknown_types_do_not_block_a_suggestion():
    s = suggest_historian_mappings([T("Filler.GoodCount", "Good parts", "Int4")])
    assert s.machines[0].best("good_count") is not None


ENV = {"PI_PW": "pw", "TOK": "secret"}


def test_build_each_kind_reads_secrets_from_the_environment_by_name():
    assert isinstance(build_history({"kind": "pi", "base_url": "https://pi/piwebapi", "username": "ro", "password_env": "PI_PW"}, ENV), PiHistory)
    assert isinstance(build_history({"kind": "canary", "base_url": "https://c/api/v2", "token_env": "TOK"}, ENV), CanaryHistory)
    assert isinstance(build_history({"kind": "influx", "base_url": "https://i", "org": "o", "bucket": "b", "token_env": "TOK"}, ENV), InfluxHistory)
    assert isinstance(build_history({"kind": "ignition", "base_url": "https://gw", "project": "racklore", "token_env": "TOK"}, ENV),
                      IgnitionGatewayHistory)


@pytest.mark.parametrize("src, msg", [
    ({"kind": "pi", "base_url": "https://p", "password": "plain"}, "secrets never go in the file"),
    ({"kind": "influx", "base_url": "https://i", "org": "o", "bucket": "b", "token": "x"}, "secrets never go in the file"),
    ({"kind": "pi", "base_url": "https://p", "write": True}, "unknown keys"),
    ({"kind": "pi", "base_url": "https://p", "password_env": "MISSING"}, "not set on this host"),
    ({"kind": "oracle", "base_url": "https://p"}, "historian kind"),
    ({"kind": "pi"}, "base_url"),
    ({"kind": "influx", "base_url": "https://i"}, "org and bucket"),
    ({"kind": "ignition", "base_url": "https://i"}, "project"),
])
def test_bad_config_is_refused(src, msg):
    with pytest.raises(CollectorConfigError, match=msg):
        build_history(src, ENV)
