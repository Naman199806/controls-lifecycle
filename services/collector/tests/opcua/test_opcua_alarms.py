"""HMI alarms over OPC UA (brief 91): alarm words and A&C events -> faulted state events. Read-only."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from collector.errors import CollectorConfigError
from collector.opcua import alarms as alarms_mod
from collector.opcua.alarms import AlarmNode, AlarmWatcher, fetch_alarm_map, node_for_tag, nodes_from_map, parse_alarm_nodes
from collector.opcua.readonly import Reading
from collector.upload import LiveBuffer
from parser.hmi import AlarmDef

M1 = UUID("0190d0a8-6a1e-7c2b-9a3e-000000000001")
T0 = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
NODE = "ns=2;s=Filler3.Alarms"
FORBIDDEN = re.compile(r"write|call|set_|add_|delete|remove|register|history_update|transfer|modify", re.I)

DEFS = [AlarmDef(number="101", text="Infeed jam", tag="Filler3.Alarms", bit=0),
        AlarmDef(number="104", text="Low air pressure", tag="Filler3.Alarms", bit=3, fault_code="E-104"),
        AlarmDef(number="12", text="Servo drive fault", tag="Filler3.FaultCode", bit=None, trigger="value",
                 trigger_value="12")]


def rd(value, sec=0, good=True, nid=NODE):
    return Reading(node_id=nid, value=value, ts=T0.replace(second=sec), good=good, status="Good")


@pytest.fixture
def buf(tmp_path):
    b = LiveBuffer(tmp_path / "live.sqlite3")
    yield b
    b.close()


def events(buf):
    out = []
    for batch in iter(lambda: buf.next_events(), []):
        for b in batch:
            out += b.items
            buf.remove("events", b.ids)
    return out


def watcher(buf, **kw):
    nodes = [AlarmNode(NODE, M1, "Filler3.Alarms"), AlarmNode("ns=2;s=Filler3.FaultCode", M1, "Filler3.FaultCode")]
    return AlarmWatcher(buf, nodes, {M1: DEFS}, **kw)


def test_alarm_word_bits_become_faulted_events(buf):
    w = watcher(buf)
    w.handle(NODE, rd(0))
    w.handle(NODE, rd(0b1001, sec=1))                  # bits 0 and 3 come on together
    w.handle(NODE, rd(0b1001, sec=2))                  # unchanged: nothing new
    w.handle(NODE, rd(0b1000, sec=3))                  # 101 clears
    w.handle(NODE, rd(None, sec=4, good=False))
    w.handle("ns=2;s=Filler3.FaultCode", rd(12, sec=5, nid="ns=2;s=Filler3.FaultCode"))
    got = events(buf)
    assert [(e["state"], e["reason_code"], e["reason_text"]) for e in got] == [
        ("faulted", "101", "Infeed jam"), ("faulted", "E-104", "Low air pressure"),
        ("faulted", "12", "Servo drive fault")]
    assert got[0]["ts"] == T0.replace(second=1).isoformat()
    assert w.stats["alarms_raised"] == 3 and w.stats["alarms_cleared"] == 1 and w.stats["bad_status"] == 1
    assert w.active(M1) == {"104", "12"}


def test_clear_state_closes_the_stop_once_all_alarms_clear(buf):
    w = watcher(buf, clear_state="running")
    w.handle(NODE, rd(0b1001))
    w.handle(NODE, rd(0b0001, sec=1))
    w.handle(NODE, rd(0, sec=2))
    assert [e["state"] for e in events(buf)] == ["faulted", "faulted", "running"]
    with pytest.raises(CollectorConfigError):
        watcher(buf, clear_state="faulted")


def test_forget_raises_active_alarms_again_after_reconnect(buf):
    w = watcher(buf)
    w.handle(NODE, rd(1))
    w.forget()
    w.handle(NODE, rd(1, sec=1))
    assert [e["reason_code"] for e in events(buf)] == ["101", "101"]


def test_alarms_and_conditions_events(buf):
    w = watcher(buf)
    w.handle_condition(M1, {"ConditionName": "104", "Message": "Low air pressure", "ActiveState": "Active",
                            "Time": T0})
    w.handle_condition(M1, {"ConditionName": "104", "ActiveState": True, "Time": T0})            # repeat
    w.handle_condition(M1, {"ConditionName": "X1", "Message": "infeed jam", "ActiveState": True})  # by text
    w.handle_condition(M1, {"ConditionName": "Door", "Message": "Guard door open", "ActiveState": True})
    w.handle_condition(M1, {"ConditionName": "104", "ActiveState": "Inactive"})
    w.handle_condition(M1, {"ConditionName": "104", "ActiveState": None})
    got = events(buf)
    assert [(e["reason_code"], e["reason_text"]) for e in got] == [
        ("E-104", "Low air pressure"), ("101", "Infeed jam"), ("Door", "Guard door open")]
    assert w.stats["events_unmapped"] == 1 and w.stats["events_ignored"] == 1


def test_start_prefers_events_and_refuses_writable(buf):
    class Session:
        def __init__(self, writable=(), events=True):
            self.writable, self.calls = list(writable), []
            if events:
                self.subscribe_events = self._events

        async def check_read_only(self, ids):
            return [i for i in ids if i in self.writable]

        async def subscribe(self, ids, ms, cb):
            self.calls.append(("subscribe", tuple(ids)))

        async def _events(self, ms, cb):
            self.calls.append(("events", ms))
            cb({"ConditionName": "101", "ActiveState": True, "Time": T0})

        async def read(self, ids):
            return [rd(8, nid=i) if i == NODE else rd(0, nid=i) for i in ids]

    w = watcher(buf)
    s = Session()
    assert asyncio.run(w.start(s, 500, event_machine=M1)) == "events"
    assert [e["reason_code"] for e in events(buf)] == ["101"]
    s2 = Session(events=False)
    assert asyncio.run(watcher(buf).start(s2, 500, event_machine=M1)) == "subscribe"
    assert s2.calls == [("subscribe", (NODE, "ns=2;s=Filler3.FaultCode"))]
    with pytest.raises(CollectorConfigError):
        asyncio.run(watcher(buf).start(Session(writable=[NODE]), 500))
    w3 = watcher(buf)
    asyncio.run(w3.poll_once(s2))
    assert [e["reason_code"] for e in events(buf)] == ["E-104"]


def test_config_helpers():
    assert node_for_tag("ns=2;s={tag}", "DB_Alarms.AlarmWord1") == "ns=2;s=DB_Alarms.AlarmWord1"
    with pytest.raises(CollectorConfigError):
        node_for_tag("ns=2;s=x", "t")
    nodes = nodes_from_map(M1, DEFS + [AlarmDef(number="A", text="", tag="Lvl", bit=None, trigger="analog")],
                           "ns=2;s={tag}")
    assert [n.tag for n in nodes] == ["Filler3.Alarms", "Filler3.FaultCode"]
    assert parse_alarm_nodes([{"node_id": NODE, "machine_id": str(M1), "tag": "Filler3.Alarms"}]) == [
        AlarmNode(NODE, M1, "Filler3.Alarms")]
    for bad in ([{"node_id": NODE}], [{"node_id": NODE, "machine_id": "x", "tag": "t"}],
                [{"node_id": NODE, "machine_id": str(M1), "tag": "t", "write": True}]):
        with pytest.raises(CollectorConfigError):
            parse_alarm_nodes(bad)


def test_fetch_alarm_map_over_http():
    def handler(req: httpx.Request):
        assert req.method == "GET" and req.url.path == "/collector/alarm-map"
        assert req.url.params["machine_id"] == str(M1)
        return httpx.Response(200, json={"items": [
            {"alarm_number": "101", "alarm_text": "Infeed jam", "fault_code": "101", "tag": "W", "bit": 0,
             "trigger": "bit", "trigger_value": None, "severity": 1}]})
    http = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(handler))
    (a,) = fetch_alarm_map(http, M1)
    assert (a.number, a.tag, a.bit, a.fault_code) == ("101", "W", 0, "101")
    bad = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    with pytest.raises(CollectorConfigError):
        fetch_alarm_map(bad, M1)


def test_alarm_module_is_read_only():
    bad = {n for n in dir(AlarmWatcher) if not n.startswith("_") and FORBIDDEN.search(n)}
    assert not bad, f"AlarmWatcher exposes {bad}"
    src = Path(alarms_mod.__file__).read_text(encoding="utf-8")
    calls = re.compile(r"\.(write_value|write_attribute|set_value|set_attribute|call_method|call\(|add_nodes|"
                       r"delete_nodes|history_update|set_writable)")
    assert not calls.findall(src)
    # the only HTTP verb it uses is GET
    assert not re.search(r"http\.(post|put|patch|delete)\(", src)
