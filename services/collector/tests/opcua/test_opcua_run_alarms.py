"""run.py wiring (brief 97, follow-up from brief 91): [[opcua.alarms]] config, AlarmWatcher and WatchlistSync in
the collector loop. A fake read-only session plays the OPC UA server (no network); a MockTransport plays the API.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from uuid import UUID

import httpx
import pytest

from collector.errors import CollectorConfigError
from collector.opcua.readonly import Reading
from collector.opcua.run import AlarmSettings, load_live_config, parse_live_config, run_collector, split_alarm_config

M1 = UUID("0190d0a8-6a1e-7c2b-9a3e-000000000001")
ALARM_NODE = "ns=2;s=Filler3.Alarms"
FORBIDDEN = re.compile(r"\b(write|call|set_value|write_value|add_node|delete)\w*\(", re.I)


def raw_cfg(tmp_path, mode="subscribe", **opcua):
    return {"api_url": "https://api.example.test", "api_key_env": "K", "state_dir": str(tmp_path),
            "flush_interval_s": 0.1,
            "opcua": {"endpoint": "opc.tcp://plc.test:4840", "mode": mode, "interval_ms": 100,
                      "tags": [{"node_id": "ns=2;s=Filler3.FillWeight", "machine_id": str(M1), "tag": "Fill weight"}],
                      **opcua}}


class FakeSession:
    """Read-only session stand-in: records subscriptions; `push` delivers a data change like the server would."""

    def __init__(self, values=None, writable=()):
        self.values = dict(values or {})
        self.writable = set(writable)
        self.subs: list[tuple[list[str], object]] = []
        self.user = "reader"
        self.connected = False

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.connected = False

    async def read(self, ids):
        now = datetime.now(timezone.utc)
        return [Reading(n, self.values.get(n, 1), now, True, "Good") for n in ids]

    async def subscribe(self, ids, period_ms, cb):
        self.subs.append((list(ids), cb))

    async def unsubscribe_all(self):
        self.subs = []

    async def check_read_only(self, ids):
        return [n for n in ids if n in self.writable]

    def subscribed(self) -> set[str]:
        return {n for ids, _ in self.subs for n in ids}

    def push(self, node, value):
        r = Reading(node, value, datetime.now(timezone.utc), True, "Good")
        for ids, cb in self.subs:
            if node in ids:
                cb(node, r)


class Api:
    def __init__(self, *, alarm_map_down=0, watch=()):
        self.alarm_map_down = alarm_map_down
        self.watch = list(watch)
        self.posts: list[tuple[str, dict]] = []
        self.gets: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET":
            self.gets.append(path)
            if path == "/collector/alarm-map":
                if self.alarm_map_down > 0:
                    self.alarm_map_down -= 1
                    return httpx.Response(503, json={})
                return httpx.Response(200, json={"items": [
                    {"alarm_number": "101", "alarm_text": "Infeed jam", "tag": "Filler3.Alarms", "bit": 0,
                     "trigger": "bit", "fault_code": "E-101"},
                    {"alarm_number": "104", "alarm_text": "Low air", "tag": "Filler3.Alarms", "bit": 3,
                     "trigger": "bit", "fault_code": "E-104"}]})
            if path == "/collector/watchlist":
                return httpx.Response(200, json={"items": [{"tag": t, "reason": "fault_trace", "expires_at": None}
                                                           for t in self.watch]})
            return httpx.Response(404, json={})
        self.posts.append((path, json.loads(request.content)))
        return httpx.Response(200, json={})

    def events(self):
        return [e for p, b in self.posts if p == "/collector/events" for e in b["events"]]

    def samples(self):
        return [s for p, b in self.posts if p == "/collector/samples" for s in b["samples"]]


async def until(cond, seconds=3.0):
    for _ in range(int(seconds / 0.02)):
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


# ---- config -------------------------------------------------------------------------------------

def test_alarm_sections_are_split_out_and_validated(tmp_path):
    raw = raw_cfg(tmp_path, alarms=[{"node_id": ALARM_NODE, "machine_id": str(M1), "tag": "Filler3.Alarms"}],
                  alarm_options={"node_template": "ns=2;s={tag}", "clear_state": "running", "watchlist": True,
                                 "refresh_s": 30})
    cfg, al = parse_live_config(raw, base_dir=tmp_path)
    assert cfg.opcua.endpoint == "opc.tcp://plc.test:4840"
    assert [n.node_id for n in al.nodes] == [ALARM_NODE] and al.alarm_machines == [M1]
    assert al.watchlist and al.refresh_s == 30 and al.clear_state == "running"
    rest, none = split_alarm_config(raw_cfg(tmp_path))
    assert none == AlarmSettings() and not none.alarms_enabled
    bad = [{"alarm_options": {"node_template": "ns=2;s=fixed"}},             # no {tag}
           {"alarm_options": {"watchlist": True}},                              # needs a template
           {"alarm_options": {"write_back": True}},                             # there is no write option
           {"alarm_options": {"clear_state": "faulted"}},
           {"alarm_options": {"events_machine": "not-a-uuid"}},
           {"alarms": [{"node_id": ALARM_NODE, "machine_id": str(M1), "tag": "x", "writable": True}]}]
    for extra in bad:
        with pytest.raises(CollectorConfigError):
            parse_live_config(raw_cfg(tmp_path, **extra), base_dir=tmp_path)


def test_load_from_toml(tmp_path):
    p = tmp_path / "opcua.toml"
    p.write_text(f'''api_url = "https://api.example.test"
api_key_env = "K"
[opcua]
endpoint = "opc.tcp://plc.test:4840"
[[opcua.tags]]
node_id = "ns=2;s=Filler3.FillWeight"
machine_id = "{M1}"
tag = "Fill weight"
[[opcua.alarms]]
node_id = "{ALARM_NODE}"
machine_id = "{M1}"
tag = "Filler3.Alarms"
[opcua.alarm_options]
node_template = "ns=2;s={{tag}}"
''', encoding="utf-8")
    cfg, al = load_live_config(p)
    assert cfg.opcua.tags[0].tag == "Fill weight" and al.nodes[0].tag == "Filler3.Alarms"
    with pytest.raises(CollectorConfigError):
        load_live_config(tmp_path / "missing.toml")


# ---- the loop -------------------------------------------------------------------------------------

def run_with(tmp_path, api, session, scenario, **raw_extra):
    cfg, al = parse_live_config(raw_cfg(tmp_path, **raw_extra), base_dir=tmp_path)
    http = httpx.Client(base_url=cfg.api_url, transport=httpx.MockTransport(api))

    async def main():
        stop = asyncio.Event()
        stats: dict = {}
        task = asyncio.create_task(run_collector(cfg, http=http, stop=stop, session_factory=lambda: session,
                                                 stats_out=stats, alarms=al, reconnect_base_s=0.05))
        try:
            await scenario(stats)
        finally:
            stop.set()
            await task
        return stats
    return asyncio.run(main())


ALARMS = {"alarms": [{"node_id": ALARM_NODE, "machine_id": str(M1), "tag": "Filler3.Alarms"}]}


def test_alarm_word_becomes_a_faulted_event(tmp_path):
    api, session = Api(), FakeSession()

    async def scenario(stats):
        assert await until(lambda: ALARM_NODE in session.subscribed())
        session.push(ALARM_NODE, 0)
        session.push(ALARM_NODE, 0b1000)                  # bit 3: low air
        assert await until(lambda: any(e["state"] == "faulted" for e in api.events()))
    stats = run_with(tmp_path, api, session, scenario, **ALARMS)
    faulted = [e for e in api.events() if e["state"] == "faulted"]
    assert [(e["reason_code"], e["reason_text"]) for e in faulted] == [("E-104", "Low air")]
    assert stats["alarm_mode"] == "subscribe" and stats["alarm_nodes"] == 1 and stats["alarm_rows"] == 2
    assert stats["alarm_alarms_raised"] == 1


def test_alarm_nodes_from_the_map_and_poll_mode(tmp_path):
    api = Api()
    session = FakeSession(values={ALARM_NODE: 0b1})       # bit 0: infeed jam, read by polling

    async def scenario(stats):
        assert await until(lambda: any(e["state"] == "faulted" for e in api.events()))
    stats = run_with(tmp_path, api, session, scenario, mode="poll",
                     alarm_options={"node_template": "ns=2;s={tag}", "machines": [str(M1)]})
    assert stats["alarm_mode"] == "poll" and stats["alarm_nodes"] == 1
    assert [e["reason_code"] for e in api.events() if e["state"] == "faulted"] == ["E-101"]


def test_a_session_that_can_write_an_alarm_node_is_refused(tmp_path):
    api, session = Api(), FakeSession(writable={ALARM_NODE})

    async def scenario(stats):
        await until(lambda: False, 0.3)
    with pytest.raises(CollectorConfigError):
        run_with(tmp_path, api, session, scenario, **ALARMS)
    assert not any(e["state"] == "faulted" for e in api.events())


def test_alarm_map_down_at_start_is_retried_while_tags_keep_flowing(tmp_path):
    api, session = Api(alarm_map_down=1), FakeSession()

    async def scenario(stats):
        assert await until(lambda: "ns=2;s=Filler3.FillWeight" in session.subscribed())
        assert ALARM_NODE not in session.subscribed()
        session.push("ns=2;s=Filler3.FillWeight", 498.0)
        assert await until(lambda: ALARM_NODE in session.subscribed(), 4.0)      # next refresh loads the map
        assert "ns=2;s=Filler3.FillWeight" in session.subscribed()
    stats = run_with(tmp_path, api, session, scenario, alarm_options={"refresh_s": 1}, **ALARMS)
    assert any(s["value"] == 498.0 for s in api.samples())
    assert stats["resubscribes"] >= 1 and stats["alarm_map_error"] is None


def test_watch_list_tags_are_subscribed_and_refreshed(tmp_path):
    api, session = Api(watch=["Capper.Torque"]), FakeSession()

    async def scenario(stats):
        assert await until(lambda: "ns=2;s=Capper.Torque" in session.subscribed())
        session.push("ns=2;s=Capper.Torque", 12.5)
        api.watch.append("Capper.AirPressure")
        assert await until(lambda: "ns=2;s=Capper.AirPressure" in session.subscribed(), 4.0)
        assert "ns=2;s=Filler3.FillWeight" in session.subscribed()            # configured tags stay
    stats = run_with(tmp_path, api, session, scenario,
                     alarm_options={"node_template": "ns=2;s={tag}", "watchlist": True, "refresh_s": 1})
    assert any(s["tag"] == "Capper.Torque" and s["value"] == 12.5 for s in api.samples())
    assert stats["watch_tags"] == 2 and "/collector/watchlist" in api.gets


def test_run_module_never_writes():
    from collector.opcua import run as run_mod
    src = open(run_mod.__file__, encoding="utf-8").read()
    code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
    code = re.sub(r'""".*?"""', "", code, flags=re.S)
    assert not FORBIDDEN.search(code)
