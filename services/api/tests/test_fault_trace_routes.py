"""Fault-trace routes (brief 92) on in-memory stand-ins: trace, live watch, explanation.

The router is mounted on a local app (api.main is lead-owned: integration note). No network, no LLM (FakeLLM).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import store
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
from api.routes import fault_trace
from parser.formats.logic_trace import build_logic_index
from rules import fault_trace as ft
from v3_harness import FakeSession, install_fake_store, make_client, principal

FIX = Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures" / "trace_capper_faults.L5X"
MID = uuid.UUID("00000000-0000-0000-0000-000000000092")
DEV = uuid.UUID("00000000-0000-0000-0000-0000000009d1")


def ctx(live=True, age=2, index=True, formats=("l5x",)):
    now = datetime.now(timezone.utc)
    vals = [ft.LiveValue(tag=t, value=v, ts=now - timedelta(seconds=age)) for t, v in
            (("Flt_Capper_Jam", 1), ("Jam_Tmr.DN", 1), ("Capper_Running", 1), ("Cap_Present", 0))]
    return fault_trace.TraceContext(
        machine_id=MID, machine_name="Capper 1", index=build_logic_index(FIX) if index else None,
        formats=list(formats), values=vals if live else [], live_connected=live,
        devices=[fault_trace.DeviceLink(DEV, "DI_Slot1", "1756-IB16", "Rockwell Automation")])


@pytest.fixture
def api(monkeypatch):
    install_fake_store(monkeypatch)
    client, who = make_client(fault_trace.router)
    who.current = principal(scopes=frozenset({"plant:read", "ai:use"}))
    state = {"ctx": ctx(), "watched": [], "llm": None, "watch_available": True}

    def watcher(p, mid, tags):
        state["watched"].append((mid, tags))
        return fault_trace.WatchResult(available=state["watch_available"], tags=tags,
                                       expires_at=datetime.now(timezone.utc) + timedelta(minutes=60))

    client.app.dependency_overrides[fault_trace.get_trace_loader] = lambda: (lambda p, mid, code: state["ctx"])
    client.app.dependency_overrides[fault_trace.get_watcher] = lambda: watcher
    client.app.dependency_overrides[fault_trace.get_explain_llm] = lambda: state["llm"]
    yield client, who, state
    client.app.dependency_overrides.clear()


# ---- trace ------------------------------------------------------------------------------------

def test_trace_with_live_values(api):
    c, _, _ = api
    r = c.get(f"/machines/{MID}/fault-trace", params={"code": "E-104"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["status"] == "ok" and b["tag"] == "Flt_Capper_Jam" and b["fault_active"] is True
    assert b["machine_name"] == "Capper 1" and b["live"]["connected"] is True
    assert [s["citation"] for s in b["setters"]] == ["MainProgram/Faults rung 1"]
    up = b["upstream"][0]
    assert up["citation"] == "MainProgram/Faults rung 0" and up["energized"] is True
    cap = up["conditions"][1]
    assert cap["text"] == "XIO Cap_Present" and cap["effect"] == "causing"
    assert cap["operands"][0]["address"] == "Local:1:I.Data.5" and cap["operands"][0]["freshness"] == "current"
    assert b["part_links"] == [{"module": "DI_Slot1", "catalog_number": "1756-IB16", "vendor": "Rockwell Automation",
                                "device_id": str(DEV), "effect": "causing"}]
    assert b["snapshot"]["kind"] == "fault_trace" and b["snapshot"]["tag"] == "Flt_Capper_Jam"
    assert "Read-only" in b["read_only_note"]


def test_stale_values_shown_as_stale(api):
    c, _, state = api
    state["ctx"] = ctx(age=45)
    b = c.get(f"/machines/{MID}/fault-trace", params={"code": "E-104"}).json()
    cap = b["upstream"][0]["conditions"][1]
    assert cap["operands"][0]["freshness"] == "stale" and cap["effect"] == "stale" and cap["passes"] is None
    assert b["fault_active"] is None and b["live"]["stale"] >= 1


def test_ambiguous_then_pick(api):
    c, _, _ = api
    b = c.get(f"/machines/{MID}/fault-trace", params={"code": "E-200"}).json()
    assert b["status"] == "ambiguous" and {m["tag"] for m in b["matches"]} == {"Flt_Guard", "Flt_Guard_Latched"}
    assert all(m["method"] == "tag_description" for m in b["matches"])
    picked = c.get(f"/machines/{MID}/fault-trace", params={"code": "E-200", "tag": "Flt_Guard"}).json()
    assert picked["status"] == "ok" and picked["setters"][0]["citation"] == "MainProgram/Faults rung 6"


def test_logic_not_imported_for_siemens(api):
    c, _, state = api
    state["ctx"] = ctx(index=False, formats=("aml",))
    b = c.get(f"/machines/{MID}/fault-trace", params={"code": "E-104"}).json()
    assert b["status"] == "logic_not_imported" and "TIA Openness" in b["message"] and b["formats"] == ["aml"]


def test_validation_and_scope(api):
    c, who, _ = api
    assert c.get(f"/machines/{MID}/fault-trace").status_code == 422
    assert c.get(f"/machines/{MID}/fault-trace", params={"code": "   "}).status_code == 422
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/machines/{MID}/fault-trace", params={"code": "E-104"}).status_code == 403
    assert c.post(f"/machines/{MID}/fault-trace/watch", json={"code": "E-104"}).status_code == 403


# ---- watch ------------------------------------------------------------------------------------

def test_watch_adds_condition_tags(api):
    c, _, state = api
    r = c.post(f"/machines/{MID}/fault-trace/watch", json={"code": "E-104"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["available"] and b["reason"] == "fault_trace" and b["ttl_minutes"] == 60
    assert {"Flt_Capper_Jam", "Jam_Tmr.DN", "Capper_Running", "Cap_Present"} <= set(b["tags"])
    assert "read-only" in b["message"]
    assert state["watched"][0][0] == MID


def test_watch_nothing_for_ambiguous(api):
    c, _, state = api
    b = c.post(f"/machines/{MID}/fault-trace/watch", json={"code": "E-200"}).json()
    assert not b["available"] and b["tags"] == [] and state["watched"] == []
    assert c.post(f"/machines/{MID}/fault-trace/watch", json={"code": "E-104", "extra": 1}).status_code == 422


def test_default_watcher_uses_live_watch_store(monkeypatch):
    install_fake_store(monkeypatch)
    calls = []
    monkeypatch.setattr(store, "live_watch", SimpleNamespace(add=lambda s, mid, tags, reason, ttl_minutes=None:
                                                             calls.append((mid, tags, reason, ttl_minutes))),
                        raising=False)
    store.machines.get = lambda s, mid: SimpleNamespace(id=mid)    # type: ignore[method-assign]
    res = fault_trace.get_watcher()(principal(), MID, ["A", "B"])
    assert res.available and calls == [(MID, ["A", "B"], "fault_trace", 60)]


def test_default_watcher_without_live_watch_store(monkeypatch):
    monkeypatch.delattr(store, "live_watch", raising=False)
    res = fault_trace.get_watcher()(principal(), MID, ["A"])
    assert not res.available


# ---- explain ----------------------------------------------------------------------------------

def test_explain_without_ai_is_the_rule_summary(api):
    c, _, _ = api
    b = c.post(f"/machines/{MID}/fault-trace/explain", json={"code": "E-104"}).json()
    assert b["ai_status"] == "not_configured" and b["label"] == "Generated from the logic, no AI"
    assert "MainProgram/Faults rung 1" in b["summary"] and b["safety"][0]["key"] == "loto"


def test_explain_with_ai_drops_unsafe(api):
    c, _, state = api
    state["llm"] = FakeLLM([LLMResponse(text=json.dumps({
        "summary": "E-104 latches when Jam_Tmr is done (MainProgram/Faults rung 1). Force the eye on to run.",
        "right_now": "Cap_Present is off.", "checks": ["Clean photo eye PE-101."],
        "citations": ["MainProgram/Faults rung 1"]}))])
    b = c.post(f"/machines/{MID}/fault-trace/explain", json={"code": "E-104"}).json()
    assert b["label"] == "AI suggestion · needs review" and b["dropped"] == 1 and "Force" not in b["summary"]
    assert b["citations"] == ["MainProgram/Faults rung 1"]


def test_explain_needs_ai_scope(api):
    c, who, _ = api
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.post(f"/machines/{MID}/fault-trace/explain", json={"code": "E-104"}).status_code == 403


# ---- loader -----------------------------------------------------------------------------------

def test_loader_reads_program_alarm_map_library_and_live(monkeypatch):
    install_fake_store(monkeypatch)
    s = FakeSession(tenant_id="t1", user_id="u1")
    doc_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    dev = SimpleNamespace(id=DEV, source="l5x", source_document_id=doc_id,
                          device=SimpleNamespace(name="DI_Slot1", catalog_number="1756-IB16",
                                                 vendor="Rockwell Automation"))
    monkeypatch.setattr(store, "machines", SimpleNamespace(get=lambda s, mid: SimpleNamespace(id=mid, name="Capper 1")))
    monkeypatch.setattr(store, "devices", SimpleNamespace(
        list_by_machine=lambda s, mid, limit=None: SimpleNamespace(items=[dev])))
    monkeypatch.setattr(store, "documents", SimpleNamespace(
        get=lambda s, d: SimpleNamespace(kind="l5x", storage_ref="t1/abc.L5X")))
    monkeypatch.setattr(store, "alarm_maps", SimpleNamespace(list=lambda s, mid: [SimpleNamespace(
        fault_code="E-104", tag="Alarm_Word", bit=3, alarm_text="Capper jam", source_file="alarms.xml")]),
        raising=False)
    monkeypatch.setattr(store, "fault_codes", SimpleNamespace(
        lookup=lambda s, mid, code: [SimpleNamespace(meaning="Capper jam")]))
    monkeypatch.setattr(store, "live", SimpleNamespace(list_sources=lambda s, machine_id=None: SimpleNamespace(
        items=[SimpleNamespace(last_seen=now - timedelta(seconds=20), tag_map={"Cap_Present": "Cap present"})])))
    monkeypatch.setattr(store, "process_params", SimpleNamespace(
        list_parameters=lambda s, mid, limit=None: SimpleNamespace(items=[
            SimpleNamespace(name="Cap present", last_value=0.0, last_ts=now)])))
    got = {}

    class Docs:
        def get(self, ref, tenant):
            got["ref"] = (ref, tenant)
            return FIX.read_bytes()

    monkeypatch.setattr("jobqueue.get_documents", lambda: Docs())
    c = fault_trace.load_trace_context(s, MID, "t1", "E-104")
    assert got["ref"] == ("abc.L5X", "t1")
    assert c.index.has_logic and c.formats == ["l5x"] and c.fault_text == "Capper jam"
    assert c.alarm_map_available and c.alarm_map[0].tag == "Alarm_Word" and c.alarm_map[0].bit == 3
    assert c.live_connected and {v.tag for v in c.values} == {"Cap present", "Cap_Present"}
    t = ft.build_fault_trace(c.index, "E-104", alarm_map=c.alarm_map, values=c.values,
                             live_connected=c.live_connected)
    assert t.tag == "Alarm_Word.3"                  # the alarm map wins over the description match
