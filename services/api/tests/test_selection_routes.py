"""Selection routes (brief 79) on in-memory stand-ins: options, requirement proposal, spec match.

The router is mounted on a local app (api.main is lead-owned: integration note). FakeLLM only.
"""
from __future__ import annotations

import json
import uuid

import pytest

import store
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
from api.routes import selection as sel
from store.alerts import DeviceFact, ScanFacts, SpareFact
from v3_harness import TENANT_B, USER_B, FakeSession, install_fake_store, make_client, principal

BOTTLE = "Detect clear PET bottle, 2 m/s, 50 mm gap, washdown, 24 VDC PNP, M12"
REQ = {"clear_objects": True, "object_speed_m_s": 2, "object_gap_mm": 50, "washdown": True,
       "supply_type": "DC", "supply_v": 24, "output": "pnp", "connector": "m12"}
SRC = "https://vendor.example/notices/SYN-WLG16-C69"


class FakeFacts:
    def __init__(self):
        self.devices: dict[str, list] = {}
        self.spares: dict[str, list] = {}

    def scan_facts(self, s):
        return ScanFacts(devices=tuple(self.devices.get(s.tenant_id, [])), spares=tuple(self.spares.get(s.tenant_id, [])))


def dev(plant_id, cat, machine="Filler 2", status=None, url=None):
    from parser import normalize_catalog_number
    base, series = normalize_catalog_number(cat)
    return DeviceFact(id=uuid.uuid4(), name=cat, machine_id=uuid.uuid4(), machine_name=machine, plant_id=plant_id,
                      criticality=3, downtime_cost_per_hour=None, raw_catalog_number=cat, catalog_number=base,
                      series=series, vendor="SICK AG", is_controller=False, lifecycle_status=status,
                      lifecycle_source_url=url, lifecycle_checked_on=None)


def spare(plant_id, cat, qty, room="Main stores"):
    from parser import normalize_catalog_number
    base, series = normalize_catalog_number(cat)
    return SpareFact(storeroom_id=uuid.uuid4(), storeroom_name=room, plant_id=plant_id, raw_catalog_number=cat,
                     catalog_number=base, series=series, manufacturer=None, quantity=qty)


@pytest.fixture
def api(monkeypatch):
    install_fake_store(monkeypatch)
    facts = FakeFacts()
    monkeypatch.setattr(store, "alerts", facts, raising=False)
    client, who = make_client(sel.router)
    who.current = principal(scopes=frozenset({"plant:read", "ai:use"}))
    yield client, who, facts
    client.app.dependency_overrides.clear()


def plant(name="Bottling", tenant=None, user=None):
    from store import plants
    p = principal()
    return plants.create(FakeSession(tenant_id=tenant or p.tenant_id, user_id=user or p.user_id), name).id


def use_llm(client, llm):
    client.app.dependency_overrides[sel.get_selection_llm] = lambda: llm


# ---- options -------------------------------------------------------------------------------

def test_options_list_form_choices(api):
    client, _, _ = api
    r = client.get("/selection/options")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["policy_version"] == "selection-1.0.0"
    assert b["synthetic_catalog"] is True and b["part_count"] >= 40
    assert "pnp" in b["outputs"] and "IP69K" in b["ip_ratings"] and "m12" in b["connectors"]
    assert "retroreflective_clear" in b["sensing"] and "photoelectric" in b["sensing"]
    assert set(b["fields"]) >= {"clear_objects", "supply_v", "mounting"}


# ---- requirement proposal ------------------------------------------------------------------

def test_requirement_from_text_with_ai(api):
    client, _, _ = api
    fields = [{"name": "clear_objects", "value": True, "quote": "clear PET bottle"},
              {"name": "output", "value": "pnp", "quote": "PNP"},
              {"name": "ip_rating", "value": "IP69K", "quote": "IP69K"}]       # not in the text: dropped
    use_llm(client, FakeLLM([LLMResponse(text=json.dumps({"fields": fields}), model="fake-1")]))
    r = client.post("/selection/requirement", json={"text": BOTTLE})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["ai_status"] == "used"
    assert b["requirement"]["clear_objects"] is True and b["requirement"]["ip_rating"] is None
    assert b["requirement"]["supply_v"] == 24          # keyword reader filled the gap
    assert [d["name"] for d in b["dropped"]] == ["ip_rating"]
    assert "needs review" in b["label"]


def test_requirement_without_provider(api):
    client, _, _ = api
    use_llm(client, None)
    r = client.post("/selection/requirement", json={"text": BOTTLE})
    assert r.status_code == 200
    assert r.json()["ai_status"] == "not_configured"
    assert r.json()["requirement"]["connector"] == "m12"


def test_requirement_rejects_empty_and_long_text(api):
    client, _, _ = api
    use_llm(client, None)
    assert client.post("/selection/requirement", json={"text": "  "}).status_code == 422
    assert client.post("/selection/requirement", json={"text": "x" * 2001}).status_code == 422


def test_requirement_needs_ai_scope(api):
    client, who, _ = api
    who.current = principal(scopes=frozenset({"plant:read"}))
    use_llm(client, None)
    assert client.post("/selection/requirement", json={"text": BOTTLE}).status_code == 403


# ---- match ---------------------------------------------------------------------------------

def test_match_without_plant(api):
    client, _, _ = api
    r = client.post("/selection/match", json={"requirement": REQ})
    assert r.status_code == 200, r.text
    b = r.json()
    assert len(b["best"]) == 3
    assert b["derived"][0]["value"] == 12.5
    assert b["on_shelf"] == [] and b["plant_id"] is None
    assert all(c["source"].startswith("https://datasheets.example/") for c in b["best"][0]["checks"]
               if c["field"] not in ("on_shelf", "installed"))
    assert "a person confirms" in b["note"].lower()


def test_match_prefers_shelf_and_installed_base(api):
    client, _, facts = api
    pid = plant()
    t = principal().tenant_id
    facts.devices[t] = [dev(pid, "SYN-WLG16-C69", machine="Filler 2")]
    facts.spares[t] = [spare(pid, "SYN-O5G-CLR", 2), spare(pid, "SYN-O5G-CLR", 1, room="Line 3 cabinet")]
    r = client.post("/selection/match", json={"requirement": REQ, "plant_id": str(pid)})
    assert r.status_code == 200, r.text
    b = r.json()
    best = {c["catalog_number"]: c for c in b["best"]}
    assert best["SYN-WLG16-C69"]["installed_on"] == ["Filler 2"]
    assert best["SYN-O5G-CLR"]["on_shelf_qty"] == 3
    assert best["SYN-O5G-CLR"]["shelf_locations"] == ["Line 3 cabinet", "Main stores"]
    assert b["on_shelf"] == ["SYN-O5G-CLR"]
    assert b["plant_name"] == "Bottling"


def test_plant_lifecycle_record_overrides_datasheet(api):
    client, _, facts = api
    pid = plant()
    facts.devices[principal().tenant_id] = [dev(pid, "SYN-WLG16-C69", status="discontinued", url=SRC)]
    b = client.post("/selection/match", json={"requirement": REQ, "plant_id": str(pid)}).json()
    assert "SYN-WLG16-C69" not in [c["catalog_number"] for c in b["best"] + b["others"]]
    ex = next(e for e in b["excluded"] if e["catalog_number"] == "SYN-WLG16-C69")
    assert ex["lifecycle_from"] == "plant record"
    assert any(f["source"] == SRC for f in ex["failed"])


def test_other_plants_stock_does_not_count(api):
    client, _, facts = api
    pid, other = plant(), plant("Other")
    facts.spares[principal().tenant_id] = [spare(other, "SYN-O5G-CLR", 5)]
    b = client.post("/selection/match", json={"requirement": REQ, "plant_id": str(pid)}).json()
    assert b["on_shelf"] == []


def test_other_tenants_plant_is_404(api):
    client, _, _ = api
    theirs = plant(tenant=TENANT_B, user=USER_B)
    r = client.post("/selection/match", json={"requirement": REQ, "plant_id": str(theirs)})
    assert r.status_code == 404


def test_match_rejects_empty_and_bad_requirement(api):
    client, _, _ = api
    r = client.post("/selection/match", json={"requirement": {}})
    assert r.status_code == 422
    assert client.post("/selection/match", json={"requirement": {"output": "maybe"}}).status_code == 422
    assert client.post("/selection/match", json={"requirement": {"colour": "red"}}).status_code == 422
    assert client.post("/selection/match", json={"requirement": REQ, "limit": 50}).status_code == 422


def test_match_needs_plant_read(api):
    client, who, _ = api
    who.current = principal(scopes=frozenset({"ai:use"}))
    assert client.post("/selection/match", json={"requirement": REQ}).status_code == 403


def test_match_never_says_compatible(api):
    client, _, _ = api
    text = client.post("/selection/match", json={"requirement": REQ}).text.lower()
    assert "compatible" not in text and "safe to install" not in text
