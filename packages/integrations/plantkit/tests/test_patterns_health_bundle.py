import ast
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from integrations.plantkit import (
    ConnectionFacts, PatternInvalid, Rule, Sample, SignalFacts, Tag, build_bundle, bulk_map, estimate_skew_seconds,
    redact, scan_for_secrets, stale_reason,
)
from integrations.plantkit.bundle import REDACTED

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def tags():
    out = []
    for line in ("Line1", "Line2"):
        for m in ("Filler", "Capper"):
            for t in ("State", "GoodCount", "RejectCount", "FaultCode", "Temperature"):
                out.append(Tag(f"ns=2;s={line}.{m}.{t}", t, f"Plant/{line}/{m}/{t}"))
    return out


def test_bulk_map_by_name_pattern_maps_every_machine():
    rules = [Rule("**/State", "run_state"), Rule("**/GoodCount", "good_count"), Rule("**/RejectCount", "reject_count"),
             Rule("**/fault*", "fault_code")]
    props, problems = bulk_map(tags(), rules)
    assert not problems and len(props) == 16
    assert {p.machine_name for p in props} == {"Filler", "Capper"} and len({p.machine for p in props}) == 4
    assert sum(p.role == "run_state" for p in props) == 4


def test_a_second_tag_for_the_same_machine_and_role_is_flagged_not_silently_merged():
    extra = [*tags(), Tag("ns=2;s=Line1.Filler.StateCopy", "StateOld", "Plant/Line1/Filler/StateOld")]
    props, problems = bulk_map(extra, [Rule("Plant/Line1/Filler/State*", "run_state")])
    assert len(props) == 1 and len(problems) == 1 and "already has" in problems[0]
    props, problems = bulk_map(tags(), [Rule("Plant/Line1/*/State", "run_state")])
    assert len(props) == 2 and not problems


def test_patterns_are_case_insensitive_star_stays_in_one_folder_and_bad_input_is_refused():
    props, _ = bulk_map(tags(), [Rule("plant/line1/filler/STATE", "run_state")])
    assert [p.path for p in props] == ["Plant/Line1/Filler/State"]
    assert not bulk_map(tags(), [Rule("*/State", "run_state")])[0]               # * does not cross folders
    for bad in ("", "x" * 201):
        with pytest.raises(PatternInvalid):
            bulk_map(tags(), [Rule(bad, "run_state")])
    with pytest.raises(PatternInvalid):
        bulk_map(tags(), [Rule("**/State", "owner_of_the_plant")])
    assert not bulk_map(tags(), [Rule("(a+)+$", "run_state")])[0]                # regex syntax is literal
    from integrations.plantkit import compile_glob
    assert compile_glob("a*" * 60 + "b")("a" * 400) is False                      # hostile pattern: bounded work


def facts(**k):
    base = dict(address="a", role="run_state", last_value="1", last_seen=NOW - timedelta(seconds=5), last_status="Good")
    return SignalFacts(**{**base, **k})


def conn(**k):
    return ConnectionFacts(**{**dict(collector_last_seen=NOW - timedelta(seconds=10)), **k})


@pytest.mark.parametrize("sig,cn,code", [
    (facts(), conn(), None),
    (facts(last_seen=NOW - timedelta(minutes=30)), conn(collector_last_seen=NOW - timedelta(hours=2)), "collector_silent"),
    (facts(last_seen=None), conn(collector_last_seen=None), "collector_silent"),
    (facts(last_seen=NOW - timedelta(minutes=30)), conn(server_reachable=False), "server_unreachable"),
    (facts(last_seen=NOW - timedelta(minutes=30), last_status="BadNodeIdUnknown"), conn(), "tag_missing"),
    (facts(last_seen=NOW - timedelta(minutes=30), last_status="BadUserAccessDenied"), conn(), "no_access"),
    (facts(last_seen=NOW - timedelta(minutes=30), last_status="BadSensorFailure"), conn(), "bad_quality"),
    (facts(last_seen=NOW - timedelta(minutes=30)), conn(clock_skew_s=-180), "clock_skew"),
    (facts(last_seen=None), conn(), "never_seen"),
    (facts(last_seen=NOW - timedelta(minutes=30)), conn(buffered=40), "uploading_backlog"),
    (facts(last_seen=NOW - timedelta(minutes=30)), conn(), "no_change"),
])
def test_stale_reason_in_plain_words(sig, cn, code):
    r = stale_reason(sig, cn, NOW)
    assert (r.code if r else None) == code
    if r:
        assert r.text.endswith(".") and r.fix and "Bad" not in r.fix and "None" not in r.text


def test_skew_estimate_ignores_bad_samples_and_unstamped_ones():
    rx = NOW
    s = lambda off, good=True, ts=True: Sample("a", 1, good, "Good", rx + timedelta(seconds=off) if ts else None, rx)
    assert estimate_skew_seconds([s(-180), s(-181), s(-179), s(0, good=False), s(0, ts=False)]) == -180
    assert estimate_skew_seconds([]) is None


SECRETS = ["hunter2-plant-pass", "tok_live_9f8a7b6c5d4e3f2a1b0c", "AAAAB3NzaC1yc2EAAAADAQABAAABAQDpassphraseXXXXXXXXXXXXXXXXXXXXXXXX"]


def test_bundle_has_no_secrets_anywhere():
    pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----"
    conn_ = {"id": "c1", "kind": "opcua", "endpoint_label": "Line 1 server", "endpoint": "opc.tcp://opc:hunter2-plant-pass@10.0.0.5:4840",
             "username": "reader", "password": "hunter2-plant-pass", "api_key": "tok_live_9f8a7b6c5d4e3f2a1b0c",
             "private_key": pem, "nested": {"client_secret": "x", "note": "retry with password=hunter2-plant-pass"}}
    z = build_bundle(connection=conn_, signals=[{"address": "a", "last_value": "1", "role": "run_state"}],
                     events=[{"kind": "reconnected", "detail": {"token": "tok_live_9f8a7b6c5d4e3f2a1b0c"}}],
                     versions={"collector": "1.2.3"},
                     log_lines=["auth ok Bearer abcdefghijklmnop12345", f"key {SECRETS[2]}", "retry 3"], now=NOW)
    names = set(zipfile.ZipFile(io.BytesIO(z)).namelist())
    assert names == {"README.txt", "summary.json", "log-tail.txt"}
    blob = "".join(zipfile.ZipFile(io.BytesIO(z)).read(n).decode() for n in names)
    for s in (*SECRETS, "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC", "abcdefghijklmnop12345"):
        assert s not in blob
    assert scan_for_secrets(blob) == []
    data = json.loads(zipfile.ZipFile(io.BytesIO(z)).read("summary.json"))
    assert data["connection"]["username"] == "reader" and data["connection"]["password"] == REDACTED
    assert data["signals"][0]["last_value"] == "1" and data["versions"]["collector"] == "1.2.3"


def test_hide_hosts_option_masks_addresses():
    z = build_bundle(connection={"endpoint": "opc.tcp://10.1.2.3:4840/x"}, signals=[], events=[], versions={}, hide_hosts=True, now=NOW)
    assert "10.1.2.3" not in zipfile.ZipFile(io.BytesIO(z)).read("summary.json").decode()


def test_redact_keeps_non_secret_falsy_fields():
    assert redact({"password": "", "token": None, "ok": 0}) == {"password": "", "token": None, "ok": 0}


def test_no_write_or_method_call_anywhere_in_the_package():
    """Read-only by construction: no call to a write / method-call API appears in the source."""
    banned = {"write_value", "write_attribute", "call_method", "set_value", "add_variable", "delete_nodes", "publish", "will_set"}
    root = Path(__file__).parent.parent / "src"
    hits = []
    for f in root.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in banned:
                hits.append(f"{f.name}:{n.lineno} {n.func.attr}")
    assert hits == []
