"""E2E (brief 78): MES downtime -> top losses -> AI options with cited evidence -> payback by the rules -> a person
edits the inputs, accepts one (it becomes a work order) and rejects another -> dashboard "Top opportunity".

AI proposes and cites; it never states money (an option that does is dropped). rules.payback computes every
number from inputs shown and editable, and its version is stored with each proposal. FakeLLM only, in-memory
store stand-ins (services/api/tests); the real store is covered by packages/store/tests/test_proposals_db.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

STOPS = (
    "Start Time,End Time,Machine,Line,Reason Code,Reason,Category\n"
    "2026-11-24 06:40,2026-11-24 07:30,Filler PLC cell,Filler line 1,JAM,Bottle jam at infeed,Unplanned\n"
    "2026-11-26 06:40,2026-11-26 07:30,Filler PLC cell,Filler line 1,JAM,Bottle jam at infeed,Unplanned\n"
    "2026-11-28 09:00,2026-11-28 09:30,Filler PLC cell,Filler line 1,CIP,Clean in place,Planned\n"
    "2026-11-29 14:00,2026-11-29 14:40,Palletizing robot,Filler line 1,GRP,Gripper vacuum lost,Unplanned\n"
).encode()


class LineEngineerLLM:
    """Scripted, no network: cites what the prompt offers; one option sneaks in a price and is dropped."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        prompt = messages[0].text
        self.prompts.append(prompt)
        if "JAM" in prompt:
            options = [
                {"category": "poka_yoke", "title": "Fallen-bottle sensor before the star wheel",
                 "what": "Photo eye stops the infeed before a fallen bottle reaches the star wheel.",
                 "why": "100 min of jams at the infeed in a week.", "risks": ["Nuisance trips on wet bottles"],
                 "sources": ["loss", "wo:WO-77"], "labour_hours": [6, 10], "install_downtime_minutes": [60, 90]},
                {"category": "automation", "title": "Servo infeed with automatic format change",
                 "what": "Replace the mechanical infeed.", "why": "Jams repeat every shift change.",
                 "risks": ["Twelve week lead time"], "sources": ["loss"]},
                {"category": "fix", "title": "Tighten the rails, about $300 in parts", "what": "Rails.",
                 "why": "Cheap.", "sources": ["loss"]},
            ]
        else:
            options = [{"category": "spare", "title": "Keep a vacuum cup set on the shelf",
                        "what": "Stock one gripper vacuum cup set for the robot.", "why": "40 min stop waiting.",
                        "risks": [], "sources": ["loss"]}]
        return LLMResponse(text=json.dumps({"options": options}), model="fake-model-1", usage=Usage(600, 120))


@pytest.fixture
def env(monkeypatch):
    import store

    from ai.features.proposals import MachineFacts, Source
    from api.routes import kpis, machines, plants, proposals
    from kpis_fake import FakeKpis, FakeRiskScores
    from proposals_fake import FakeProposals
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "kpis", FakeKpis(db), raising=False)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    repo = FakeProposals(db)
    monkeypatch.setattr(store, "proposals", repo, raising=False)
    c, who = make_client(plants.router, machines.router, kpis.router, proposals.router)  # until main.py has them
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ingest:write", "ai:use"}))
    llm = LineEngineerLLM()

    def facts(s, machine_id, reason_code):
        m = store.machines.get(s, machine_id)
        wo = Source("wo:WO-77", "work_order", "Work order WO-77 (2026-10-12)", "Infeed guide rail bent; replaced")
        return m, MachineFacts(str(machine_id), m.name, sources=(wo,) if reason_code == "JAM" else ())

    c.app.dependency_overrides[proposals.get_proposals_llm] = lambda: llm
    c.app.dependency_overrides[proposals.get_facts_loader] = lambda: facts
    return c, repo, llm


def test_losses_to_costed_proposals_to_work_order_and_dashboard(env):
    c, repo, llm = env
    pid = c.post("/plants", json={"name": "Akron Assembly"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 1"}).json()["id"]
    filler = c.post(f"/lines/{lid}/machines", json={"name": "Filler PLC cell", "downtime_cost_per_hour": 1500}).json()
    c.post(f"/lines/{lid}/machines", json={"name": "Palletizing robot"})
    imp = c.post("/kpis/import", files={"file": ("stops.csv", STOPS, "text/csv")}).json()
    assert imp["matched_rows"] == 4

    # Top losses from the KPI rules feed the AI; each option cites what it rests on.
    r = c.post(f"/lines/{lid}/proposals/generate", json={"end": "2026-12-01T00:00:00Z", "days": 7})
    assert r.status_code == 200, r.text
    g = r.json()
    assert g["ai_status"] == "ok" and len(llm.prompts) == 2
    assert "[loss]" in llm.prompts[0] and "[wo:WO-77]" in llm.prompts[0] and "100" in llm.prompts[0]
    jam = g["losses"][0]
    assert (jam["loss"]["machine_name"], jam["loss"]["minutes"], jam["proposals"]) == ("Filler PLC cell", 100, 2)
    assert "money" in jam["dropped"][0]                       # "$300 in parts": the AI never states money
    items = {p["title"]: p for p in g["items"]}
    sensor = items["Fallen-bottle sensor before the star wheel"]
    servo = items["Servo infeed with automatic format change"]
    cups = items["Keep a vacuum cup set on the shelf"]
    assert (sensor["horizon"], servo["horizon"], cups["horizon"]) == ("short", "long", "short")
    assert [s["id"] for s in sensor["sources"]] == ["loss", "wo:WO-77"]

    # Money comes from the rules, from inputs the plant can see: loss/week from the data, value per minute from
    # the machine's downtime cost (1500 / 60 = 25), the category's default reduction. Costs not entered yet.
    i = sensor["inputs"]
    assert (i["loss_minutes_per_week"], i["value"]["rate_per_minute"]) == (100, 25)
    assert sensor["payback"]["payback_months"] is None and sensor["calculator_version"] == "payback-1.0"

    # The engineer enters the quote: 2 000..3 500 parts, 70/h labour. The rules recompute with ranges.
    edited = dict(i, parts_cost={"low": 2000, "high": 3500}, labour_rate_per_hour=70)
    s2 = c.put(f"/proposals/{sensor['id']}/inputs", json=edited).json()
    pb = s2["payback"]
    # one-time: parts + 6..10 h x 70 + 60..90 min x 25; recovered 40..80 min/week (poka-yoke 40-80%)
    assert pb["one_time_cost"] == {"low": 2000 + 420 + 1500, "high": 3500 + 700 + 2250}
    assert pb["recovered_minutes_per_week"] == {"low": 40, "high": 80}
    assert pb["annual_benefit"] == {"low": 40 * 25 * 50, "high": 80 * 25 * 50}
    assert pb["payback_months"] == {"low": round(3920 / 100000 * 12, 1), "high": round(6450 / 50000 * 12, 1)}
    assert pb["net_3yr"] == {"low": 3 * 50000 - 6450, "high": 3 * 100000 - 3920}
    assert pb["is_estimate"] and "Simple payback" in pb["formula"]["payback_months"]

    # A person decides: accept the sensor (it becomes a work order), reject the servo with a reason.
    assert c.post(f"/proposals/{sensor['id']}/status", json={"status": "accepted"}).json()["status"] == "accepted"
    wo = c.post(f"/proposals/{sensor['id']}/work-order").json()
    assert wo["work_order_id"] and repo.work_orders[0]["machine_id"] == filler["id"] or \
        str(repo.work_orders[0]["machine_id"]) == filler["id"]
    rej = c.post(f"/proposals/{servo['id']}/status", json={"status": "rejected", "reason": "Line replaced 2027"})
    assert rej.json()["status"] == "rejected"
    hist = c.get(f"/proposals/{servo['id']}").json()["history"]
    assert [(h["from_status"], h["to_status"], h["reason"]) for h in hist] == [
        (None, "draft", None), ("draft", "rejected", "Line replaced 2027")]

    # Dashboard tile: the open proposal with the best worst-case 3-year net, linked to the line page.
    top = c.get("/proposals/top").json()
    assert top["proposal"]["id"] == sensor["id"] and top["href"].startswith(f"/lines/{lid}/proposals")
    page = c.get(f"/lines/{lid}/proposals").json()
    assert {p["status"] for p in page["items"]} == {"accepted", "rejected", "draft"}
