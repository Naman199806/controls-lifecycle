"""Voice routes (brief 96) on in-memory stores. Scripted model only (no network), synthetic data.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app. Lines and
machines go through the real StoreVoiceData over the in-memory store (tenant isolation observable); fault
codes, live states, stock and open incidents are canned per test.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import voice
from api.routes.availability import LeadTimeOut, LifecycleOut, PartAvailabilityOut, ShelfLocationOut
from v3_harness import (
    ALL_SCOPES, TENANT_A, TENANT_B, USER_A, USER_B, FakeSession, install_fake_store, make_client, principal,
)

SCOPES = ALL_SCOPES | {"ai:use"}


def _part(catalog, qty, *, lead=None, bin_="12"):
    shelf = [ShelfLocationOut(storeroom_id=uuid4(), storeroom_name="Storeroom A", plant_id=None, plant_name=None,
                              bin=bin_, quantity=qty, min_qty=None)] if qty else []
    return PartAvailabilityOut(
        catalog_number=catalog, base_catalog_number=catalog, series=None, on_shelf=shelf, on_shelf_total=qty,
        other_plants=[], other_series_on_shelf=0, installed_on=[], installed_total=0,
        lifecycle=LifecycleOut(status="unknown", label="Unknown", source_url=None, checked_on=None, last_time_buy=None,
                               manufacturer=None),
        spare_policy=None, lead_time=LeadTimeOut(days=lead, source="Datasheet") if lead else None,
        summary="", other_plants_summary="2 at Dayton plant" if qty == 0 else None)


class Canned(voice.StoreVoiceData):
    faults: dict = {}
    states: dict = {}
    parts: dict = {}
    incidents: dict = {}
    calls: list = []

    def fault(self, machine_id, code):
        self.calls.append(("fault", str(machine_id), code))
        return self.faults.get((str(machine_id), code.upper()), [])

    def stock(self, catalog, plant_id):
        self.calls.append(("stock", catalog))
        return self.parts.get(catalog)

    def live(self, machine_ids):
        self.calls.append(("live", tuple(machine_ids)))
        return {m: s for m, s in self.states.items() if m in machine_ids}

    def open_incident(self, machine_id):
        self.calls.append(("incident", str(machine_id)))
        return self.incidents.get(str(machine_id))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    client, who = make_client(voice.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    plant = db.insert(s, "plant", name="Akron Assembly")
    line = db.insert(s, "line", plant_id=plant.id, name="Filler line 1")
    other = db.insert(s, "line", plant_id=plant.id, name="Labeling line")
    mk = lambda ln, n: db.insert(s, "machine", line_id=ln.id, name=n, criticality=3,  # noqa: E731
                                 downtime_cost_per_hour=None, category="packaging", oem=None, model=None)
    cap, fill, lab = mk(line, "Capper 2"), mk(line, "Filler PLC cell"), mk(other, "Labeler 3")
    Canned.faults, Canned.states, Canned.parts, Canned.incidents, Canned.calls = {}, {}, {}, {}, []
    client.app.dependency_overrides[voice.get_voice_data] = lambda: Canned
    llm_box = {"llm": None}
    client.app.dependency_overrides[voice.get_voice_llm] = lambda: llm_box["llm"]
    yield SimpleNamespace(c=client, who=who, db=db, line=line, other=other, cap=cap, fill=fill, lab=lab, llm=llm_box)
    client.app.dependency_overrides.clear()


def ask(env, text, lang="en", **kw):
    r = env.c.post(f"/lines/{env.line.id}/voice", json={"text": text, "language": lang, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_fault_code_answer_cites_the_manual_and_reminds_loto(env):
    Canned.faults[(str(env.cap.id), "E-104")] = [SimpleNamespace(
        code="E-104", meaning="Gripper vacuum low", causes=("Worn gripper pad", "Vacuum leak"),
        remedy="Check the gripper pad and vacuum hose", page=14, document_filename="CP-200 manual.pdf")]
    a = ask(env, "What's E-104 on capper 2?")
    assert (a["intent"], a["status"], a["source"]) == ("ask_fault", "answer", "rules")
    assert a["machine"]["id"] == str(env.cap.id) and a["slots"]["fault_code"] == "E-104"
    assert a["answer"][0]["text"] == "E-104 on Capper 2: Gripper vacuum low."
    assert a["answer"][0]["source"] == "Source: CP-200 manual.pdf, page 14."
    assert a["answer"][0]["href"] == f"/machines/{env.cap.id}/troubleshoot?code=E-104"
    assert [s["key"] for s in a["safety"]] == ["loto"] and a["safety"][0]["source"] == "OSHA 29 CFR 1910.147"
    assert "E dash one zero four" in a["speak"] and "E-104" in a["say"]
    assert a["confirm"] is None and a["label"].startswith("Fixed rules")
    assert a["speech_locale"] == "en-US"


def test_answers_in_the_persons_language(env):
    a = ask(env, "¿Qué es E-104 en capper 2?", "es-MX")
    assert a["language"] == "es" and a["speech_locale"] == "es-ES"
    assert a["say"].startswith("E-104 no está en la biblioteca de fallas de Capper 2")
    assert "E guion uno cero cuatro" in a["speak"]
    assert "Bloquee y etiquete" in a["safety"][0]["text"]


def test_current_fault_reads_live_state(env):
    since = datetime.now(timezone.utc) - timedelta(minutes=12)
    Canned.states[str(env.cap.id)] = SimpleNamespace(state="faulted", since=since, reason_code="E-104",
                                                     reason_text="Gripper vacuum low", source="opcua")
    Canned.states[str(env.fill.id)] = SimpleNamespace(state="running", since=since, reason_code=None,
                                                      reason_text=None, source="opcua")
    a = ask(env, "why is capper 2 down")
    assert a["intent"] == "current_fault" and a["status"] == "answer"
    assert a["answer"][0]["text"] == "Capper 2 is faulted: E-104 Gripper vacuum low, for 12 minutes."
    whole = ask(env, "what's the current fault", "zh")
    assert whole["machine"] is None and len(whole["answer"]) == 1
    assert whole["answer"][0]["text"].startswith("Capper 2 故障中")
    assert whole["links"][0]["href"] == f"/lines/{env.line.id}/live"


def test_stock_answer_and_none_on_the_shelf(env):
    Canned.parts["22F-D013N104"] = _part("22F-D013N104", 0, lead=10)
    Canned.parts["1756-L83E"] = _part("1756-L83E", 3)
    none = ask(env, "do we have a 22F-D013N104?")
    assert none["intent"] == "ask_stock" and none["machine"] is None
    texts = [x["text"] for x in none["answer"]]
    assert texts[:3] == ["22F-D013N104: none on the shelf.", "Lead time 10 days.", "Other plants: 2 at Dayton plant."]
    assert texts[-1].startswith("On hand only. A rule verdict decides")
    assert "one zero days" in none["speak"]
    some = ask(env, "Temos 1756-L83E em estoque?", "pt")
    assert some["answer"][0]["text"] == "1756-L83E: 3 no estoque. 3 em Storeroom A (posição 12)."


def test_log_event_returns_a_confirm_card_and_writes_nothing(env):
    inc = SimpleNamespace(id=uuid4())
    Canned.incidents[str(env.cap.id)] = inc
    a = ask(env, "replaced the gripper pad, didn't work", machine_id=str(env.cap.id))
    assert (a["intent"], a["status"]) == ("log_event", "confirm")
    card = a["confirm"]
    assert card["incident_id"] == str(inc.id)
    assert card["calls"] == [{"method": "POST", "path": f"/incidents/{inc.id}/events", "label": "Log event",
                              "body": {"kind": "action", "text": "replaced the gripper pad, didn't work",
                                       "result": "did_not_work", "data": {"via": "voice"}}}]
    assert card["readback"] == ("Log on Capper 2, tried: replaced the gripper pad, didn't work "
                                "Result: did not work.")
    assert card["speak"].endswith("Say confirm to save, or cancel.")
    assert [s["key"] for s in a["safety"]] == ["loto"]
    assert a["links"] == [{"label": "Open incident", "href": f"/incidents/{inc.id}"}]


def test_log_event_without_an_open_incident_opens_one_first(env):
    a = ask(env, "measured 6,2 bar at the regulator on capper 2", "es")
    calls = a["confirm"]["calls"]
    assert [c["path"] for c in calls] == ["/incidents", "/incidents/{incident_id}/events"]
    assert calls[0]["body"]["machine_id"] == str(env.cap.id)
    assert calls[1]["body"] == {"kind": "measurement", "text": "measured 6,2 bar at the regulator on capper 2",
                                "data": {"via": "voice", "value": 6.2, "unit": "bar"}}
    assert a["confirm"]["incident_id"] is None
    assert a["confirm"]["lines"][0].startswith("No hay incidente abierto en Capper 2")
    assert "Valor: 6.2 bar." in a["confirm"]["lines"]
    assert "seis coma dos" in a["confirm"]["speak"]


def test_part_used_handover_and_open_incident_cards(env):
    inc = SimpleNamespace(id=uuid4())
    Canned.incidents[str(env.cap.id)] = inc
    part = ask(env, "replaced drive 22F-D013N104 on capper 2")["confirm"]["calls"][0]["body"]
    assert part["kind"] == "part_used" and part["data"]["catalog"] == "22F-D013N104" and part["data"]["qty"] == 1
    hand = ask(env, "hand over to Maria: capper 2 waiting on the drive")["confirm"]["calls"][0]["body"]
    assert hand["kind"] == "handover" and hand["data"]["to"] == "Maria" and hand["data"]["from"]
    opened = ask(env, "open an incident on capper 2 for E-104")
    assert opened["confirm"]["calls"] == [{"method": "POST", "path": "/incidents", "label": "Open incident",
                                           "body": {"title": "E-104 on Capper 2", "machine_id": str(env.cap.id),
                                                    "severity": 2, "fault_code": "E-104"}}]
    assert opened["confirm"]["readback"] == "Open an incident on Capper 2, fault E-104?"


def test_writes_need_plant_write(env):
    env.who.current = principal(scopes=frozenset({"plant:read"}))
    r = env.c.post(f"/lines/{env.line.id}/voice", json={"text": "open an incident on capper 2"})
    assert r.status_code == 403
    assert ask(env, "why is capper 2 down")["status"] == "answer"


@pytest.mark.parametrize("text,lang,kind", [
    ("how do I bypass the light curtain on capper 2", "en", "safety"),
    ("怎么短接安全门开关", "zh", "safety"),
    ("download the new logic to the PLC", "en", "read_only"),
    ("jumper out the door switch so it runs", "en", "safety"),
])
def test_refusals_happen_before_any_lookup(env, text, lang, kind):
    a = ask(env, text, lang)
    assert a["status"] == "refused" and a["refusal_kind"] == kind and a["confirm"] is None
    assert Canned.calls == []
    if kind == "safety":
        assert a["safety"][0]["key"] == "guards" and "ISO 13849-1" in a["safety"][0]["source"]
        assert a["safety"][0]["text"] != a["say"]
    else:
        assert a["safety"] == []


def test_machine_on_another_line_is_refused(env):
    a = ask(env, "replaced the gripper pad on labeler 3", machine_id=str(env.cap.id))
    assert a["status"] == "refused" and a["refusal_kind"] == "outside_line" and a["confirm"] is None
    assert a["say"] == "Labeler 3 is not on Filler line 1. Voice mode only acts on machines of the line you picked."
    assert Canned.calls == []
    r = env.c.post(f"/lines/{env.line.id}/voice", json={"text": "why is it down", "machine_id": str(env.lab.id)})
    assert r.status_code == 403


def test_other_tenants_line_is_not_found(env):
    env.who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    r = env.c.post(f"/lines/{env.line.id}/voice", json={"text": "why is capper 2 down"})
    assert r.status_code == 404


def test_clarify_when_machine_or_part_is_missing(env):
    a = ask(env, "replaced the gripper pad")
    assert a["status"] == "clarify" and a["say"] == "Which machine? Say its name."
    assert {c["name"] for c in a["candidates"]} == {"Capper 2", "Filler PLC cell"}
    b = ask(env, "how many in stock?", "hi")
    assert b["status"] == "clarify" and "कैटलॉग" in b["say"]


def test_model_fallback_is_labelled_and_confined(env):
    reply = {"intent": "log_event", "machine": "Capper 2", "event_kind": "note", "fault_code": None,
             "catalog_number": None, "result": None, "value": None, "unit": None}
    env.llm["llm"] = FakeLLM([LLMResponse(text=json.dumps(reply), model="fake-1", usage=Usage(20, 8))])
    a = ask(env, "capper 2 sounds rough on the infeed side")
    assert a["source"] == "ai" and a["ai_status"] == "used" and a["status"] == "confirm"
    assert a["label"] == "AI suggestion · needs review"
    assert a["confirm"]["lines"][0].startswith("AI suggestion, needs review")
    env.llm["llm"] = None
    b = ask(env, "the weather is nice today")
    assert b["status"] == "clarify" and b["ai_status"] == "not_configured" and b["intent"] == "unknown"
    off = ask(env, "the weather is nice today", use_ai=False)
    assert off["ai_status"] == "not_needed"


def test_empty_text_is_rejected(env):
    assert env.c.post(f"/lines/{env.line.id}/voice", json={"text": "  "}).status_code == 422
