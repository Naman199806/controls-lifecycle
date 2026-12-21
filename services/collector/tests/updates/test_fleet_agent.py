"""Cloud config, check-ins and the diagnostics bundle (brief 302). Sample data; the API is an httpx mock transport."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from collector.diagnostics import LogTail, collect, redact_text
from collector.doctor import Check
from collector.errors import CollectorConfigError
from collector.mapping import ConnectionConfig
from collector.mapping.signal_map import load_signal_map
from collector.updates import RemoteAgent, apply_config, apply_settings, load_settings
from collector.updates.remote_config import map_path

CID = "11111111-1111-1111-1111-111111111111"
SIGNAL = {"address": "ns=2;s=Filler3.State", "machine_id": "22222222-2222-2222-2222-222222222222",
          "role": "run_state"}
DOC = {"signals": {CID: [SIGNAL]}, "read": {"period_ms": 250, "flush_interval_s": 2},
       "blocked_windows": [{"start": "05:45", "end": "06:30"}]}


def connection(tmp_path: Path) -> ConnectionConfig:
    return ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                            source={}, state_dir=tmp_path)


def test_a_config_is_applied_to_the_ordinary_signal_map_file(tmp_path):
    assert apply_settings(connection(tmp_path), tmp_path).signal_map_file is None       # nothing pushed yet
    apply_config(tmp_path, 3, DOC)
    cfg = apply_settings(connection(tmp_path), tmp_path)
    assert (cfg.period_ms, cfg.flush_interval_s) == (250, 2)
    assert load_signal_map(cfg.signal_map_file).addresses == ["ns=2;s=Filler3.State"]
    assert load_settings(tmp_path)["version"] == 3
    apply_config(tmp_path, 4, {})                                   # a connection no longer named: its file goes
    assert not map_path(tmp_path, CID).exists()


@pytest.mark.parametrize("bad", [
    {"write": {"tag": 1}},
    {"read": {"allow_write": 1}},
    {"read": {"period_ms": 1}},
    {"signals": {CID: [{**SIGNAL, "setpoint": 5}]}},
    {"signals": {CID: [{**SIGNAL, "params": {"write_value": 5}}]}},
    {"signals": {CID: [{**SIGNAL, "role": "command"}]}},
    {"signals": {"../../evil": [SIGNAL]}},
    {"source": {"password": "x"}},
    {"update_key": "abc"},
])
def test_no_setting_can_enable_a_write_and_a_refused_config_changes_nothing(tmp_path, bad):
    apply_config(tmp_path, 1, DOC)
    before = map_path(tmp_path, CID).read_text()
    with pytest.raises(CollectorConfigError):
        apply_config(tmp_path, 2, {**DOC, **bad})
    assert map_path(tmp_path, CID).read_text() == before and load_settings(tmp_path)["version"] == 1


def agent_with(tmp_path, answers, **kw):
    seen: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        if request.url.path == "/collector/fleet/checkin":
            answer = answers.pop(0)
            return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)
        return httpx.Response(204)

    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.example.test")
    return RemoteAgent(http, site="Plant 1 / Line 3", state_dir=tmp_path, version="1.0.0", **kw), seen


def test_a_checkin_applies_config_leaves_the_offer_uploads_diagnostics_and_marks_health(tmp_path):
    changed: list[dict] = []
    release = {"manifest": "{}", "signature": "sig"}
    agent, seen = agent_with(tmp_path, [
        {"config": {"version": 1, "document": DOC}, "release": release, "diagnostics_id": "d1"}, {}],
        diagnostics=lambda: {"ok": True}, on_config=changed.append)
    assert agent.run_once()
    assert json.loads((tmp_path / "health.json").read_text())["version"] == "1.0.0"
    assert json.loads((tmp_path / "release-offer.json").read_text()) == release
    assert seen[1] == ("/collector/fleet/diagnostics/d1", {"bundle": {"ok": True}})
    assert changed[0]["version"] == 1
    assert agent.run_once()
    assert seen[2][1]["config_version"] == 1
    assert not (tmp_path / "release-offer.json").exists()           # no longer offered (halted)


def test_a_refused_config_is_reported_and_a_dead_api_never_raises(tmp_path):
    agent, seen = agent_with(tmp_path, [{"config": {"version": 2, "document": {"write": 1}}}, {},
                                        httpx.Response(500)])
    assert agent.run_once() and agent.run_once()
    assert seen[1][1]["config_error"].startswith("v2:") and seen[1][1]["config_version"] == 0
    assert agent.run_once() is False and agent.last_error == "HTTPStatusError"


@pytest.mark.parametrize("secret", [
    "10.20.30.40", "fe80::1ff:fe23:4567:890a", "2001:db8:0:0:0:0:2:1", "password=hunter2", "api_key: abc123def456",
    "Authorization: Bearer abcdefgh12345678", "opc.tcp://admin:hunter2@plc", "tech@plant.example",
    r"C:\Users\jsmith\collector", "cl_live_0123456789abcdef",
])
def test_redaction(secret):
    out = redact_text(f"connecting {secret} done")
    for part in ("10.20.30.40", "fe80", "db8", "hunter2", "abc123def456", "abcdefgh12345678", "tech@", "jsmith",
                 "0123456789abcdef"):
        assert part not in out


def test_redaction_keeps_times_and_versions():
    text = "2026-01-05T10:00:05 collector 1.4.0 sent 12:30 rows"
    assert redact_text(text) == text


@dataclass
class Cfg:
    state_dir: Path
    api_url: str = "https://api.example.test"
    proxy: str | None = None
    folders: tuple = ()


def test_the_bundle_has_logs_versions_buffer_clock_and_tests_without_secrets_or_ips(tmp_path):
    (tmp_path / "audit.jsonl").write_text('{"event":"upload","host":"192.168.7.9","key":"SAMPLE-KEY-9f8e7d"}\n')
    tail = LogTail()
    logger = logging.getLogger("collector.sample")
    logger.addHandler(tail)
    logger.warning("lost 10.1.1.5")
    logger.removeHandler(tail)
    bundle = collect(Cfg(tmp_path), secrets=["SAMPLE-KEY-9f8e7d"], log_tail=tail,
                     network_check=lambda c: [Check("DNS api.example.test", False, "172.16.0.1 refused")],
                     offset=lambda url, proxy: 1.5)
    assert {"versions", "buffer", "clock_offset_s", "connection_tests", "logs"} <= set(bundle)
    assert bundle["buffer"]["depth"] == 0 and bundle["clock_offset_s"] == 1.5
    text = json.dumps(bundle)
    for leak in ("192.168.7.9", "10.1.1.5", "172.16.0.1", "SAMPLE-KEY-9f8e7d"):
        assert leak not in text
    assert any("upload" in line for line in bundle["logs"]["audit.jsonl"])
