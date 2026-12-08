"""E2E (brief 102): MES data -> line model (machine order, cycle times, stops, scrap) -> the engineer enters the
buffers -> calibration replays the window against the actual OEE -> an AI proposal (brief 78) is simulated as
model changes -> OEE, throughput and bottleneck with P10-P90 -> the simulated recovered minutes feed the payback.

Deterministic: seeded Monte Carlo, the same request gives the same numbers, and the run keeps seed + versions.
The AI only proposes (scripted FakeLLM-style client, no network); every number comes from rules.line_sim and
rules.payback. In-memory store stand-ins (services/api/tests); the real store is covered in
packages/store/tests/test_line_models_db.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

END = "2026-12-01T00:00:00Z"
DAYS = range(24, 31)


def counts() -> bytes:
    rows = ["Date,Shift,Line,Shift Start,Shift End,Good,Scrap,Ideal Cycle Time (s)"]
    for d in DAYS:
        rows += [f"2026-11-{d},A,Filler line 1,06:00,14:00,7400,160,3",
                 f"2026-11-{d},B,Filler line 1,14:00,22:00,7300,140,3"]
    return ("\n".join(rows) + "\n").encode()


def stops() -> bytes:
    rows = ["Start Time,End Time,Machine,Line,Reason Code,Reason,Category"]
    for d in DAYS:
        rows += [
            f"2026-11-{d} 07:00,2026-11-{d} 07:25,Filler PLC cell,Filler line 1,JAM,Bottle jam at infeed,Unplanned",
            f"2026-11-{d} 15:30,2026-11-{d} 15:50,Filler PLC cell,Filler line 1,JAM,Bottle jam at infeed,Unplanned",
            f"2026-11-{d} 11:00,2026-11-{d} 11:10,Labeller,Filler line 1,GLUE,Glue nozzle blocked,Unplanned",
            f"2026-11-{d} 18:00,2026-11-{d} 18:30,Palletizing robot,Filler line 1,GRP,Gripper vacuum lost,Unplanned",
            f"2026-11-{d} 13:30,2026-11-{d} 14:00,Filler PLC cell,Filler line 1,CIP,Clean in place,Planned",
        ]
    return ("\n".join(rows) + "\n").encode()


class LineEngineerLLM:
    """Scripted, no network: one option per loss, citing the loss."""

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        prompt = messages[0].text
        if "JAM" in prompt:
            o = {"category": "poka_yoke", "title": "Fallen-bottle sensor before the star wheel",
                 "what": "Photo eye stops the infeed before a fallen bottle reaches the star wheel.",
                 "why": "Jams at the infeed twice a day.", "risks": [], "sources": ["loss"],
                 "labour_hours": [6, 10], "install_downtime_minutes": [60, 90]}
        else:
            o = {"category": "spare", "title": "Keep a spare on the shelf", "what": "Stock the part.",
                 "why": "Waiting for parts.", "risks": [], "sources": ["loss"]}
        return LLMResponse(text=json.dumps({"options": [o]}), model="fake-model-1", usage=Usage(500, 100))


@pytest.fixture
def env(monkeypatch):
    import store

    from ai.features.proposals import MachineFacts
    from api.routes import kpis, line_sim, machines, plants, proposals
    from kpis_fake import FakeKpis
    from line_sim_fake import FakeLineModels
    from proposals_fake import FakeProposals
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "kpis", FakeKpis(db), raising=False)
    props = FakeProposals(db)
    monkeypatch.setattr(store, "proposals", props, raising=False)
    monkeypatch.setattr(store, "line_models", FakeLineModels(db, props), raising=False)
    c, who = make_client(plants.router, machines.router, kpis.router, proposals.router, line_sim.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ingest:write", "ai:use"}))

    def facts(s, machine_id, reason_code):
        m = store.machines.get(s, machine_id)
        return m, MachineFacts(str(machine_id), m.name, sources=())

    c.app.dependency_overrides[proposals.get_proposals_llm] = lambda: LineEngineerLLM()
    c.app.dependency_overrides[proposals.get_facts_loader] = lambda: facts
    return c


def test_simulate_a_proposal_before_spending_money(env):
    c = env
    pid = c.post("/plants", json={"name": "Akron Assembly"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 1"}).json()["id"]
    names = ["Filler PLC cell", "Labeller", "Palletizing robot"]
    mids = [c.post(f"/lines/{lid}/machines", json={"name": n, "downtime_cost_per_hour": 1200}).json()["id"]
            for n in names]
    for fname, data in (("stops.csv", stops()), ("counts.csv", counts())):
        r = c.post("/kpis/import", files={"file": (fname, data, "text/csv")})
        assert r.status_code == 200 and r.json()["matched_rows"] > 0, r.text

    # 1. The model comes from the line's own data; the engineer enters what is missing (buffers).
    draft = c.get(f"/lines/{lid}/sim-model", params={"end": END, "days": 7}).json()
    assert draft["saved"] is False and [s["name"] for s in draft["model"]["stations"]] == names
    built = c.post(f"/lines/{lid}/sim-model/build", json={"end": END, "days": 7}).json()
    m = built["model"]
    assert m["actual"]["oee"] == pytest.approx((7400 + 7300) * 3 / 60 / 930)   # 960 min - 30 min CIP per day
    filler = m["stations"][0]
    assert filler["stops"][0]["reason_code"] == "JAM" and filler["stops"][0]["observed_events"] == 14
    assert any("buffer" in x.lower() for x in m["missing"])
    m["buffers"] = [300, 600]
    m["missing"] = [x for x in m["missing"] if "buffer" not in x.lower()]
    saved = c.put(f"/lines/{lid}/sim-model", json={"model": m, "expected_version": built["version"]}).json()
    assert saved["version"] == 2 and saved["model"]["buffers"] == [300, 600]

    # 2. Replaying the window must reproduce the actual OEE within the stated tolerance.
    cal = c.post(f"/lines/{lid}/sim-model/calibrate", json={"replications": 8, "seed": 7}).json()
    calib = cal["model"]["calibration"]
    assert calib["status"] == "calibrated", calib["message"]
    assert abs(calib["deviation_points"]) <= calib["tolerance_points"] == 5

    # 3. AI proposes (brief 78) ...
    g = c.post(f"/lines/{lid}/proposals/generate", json={"end": END, "days": 7, "max_losses": 1}).json()
    sensor = g["items"][0]
    assert sensor["title"].startswith("Fallen-bottle") and sensor["loss"]["machine_id"] == mids[0]
    assert sensor["inputs"]["loss_minutes_per_week"] == 315             # 14 jams x 22.5 min in a week
    edited = dict(sensor["inputs"], parts_cost={"low": 2000, "high": 3500}, labour_rate_per_hour=70)
    assert c.put(f"/proposals/{sensor['id']}/inputs", json=edited).status_code == 200

    # ... the simulation tests it on this line: same seed, same numbers.
    body = {"proposal_id": sensor["id"], "replications": 20, "seed": 11}
    run = c.post(f"/lines/{lid}/simulate", json=body).json()
    again = c.post(f"/lines/{lid}/simulate", json=body).json()
    assert run["result"] == again["result"] and run["id"] != again["id"]
    res = run["result"]
    assert run["changes"][0]["reason_code"] == "JAM" and run["changes"][0]["reduction"] == pytest.approx(0.6)
    assert res["scenario"]["oee"]["p50"] > res["baseline"]["oee"]["p50"]
    assert 0 < res["delta_oee_points"]["p10"] <= res["delta_oee_points"]["p90"]
    assert res["baseline"]["bottleneck"]["name"] in names and isinstance(res["bottleneck_shifted"], bool)
    assert run["calibration_status"] == "calibrated" and not any("calibrat" in w for w in run["warnings"])
    assert (run["seed"], run["engine_version"], run["line_model_version"]) == (11, "line-sim-1.0", 2)
    assert "OEE" in run["summary"]

    # 4. The simulated recovered minutes replace the loss x guessed reduction in the payback.
    rec = res["recovered_minutes_per_week"]
    p = c.post(f"/sim-runs/{run['id']}/apply-to-proposal").json()
    pb = p["payback"]
    assert pb["recovered_minutes_per_week"]["low"] == pytest.approx(rec["p10"], abs=0.02)
    assert pb["recovered_minutes_per_week"]["high"] == pytest.approx(rec["p90"], abs=0.02)
    assert pb["payback_months"]["low"] is not None and pb["calculator_version"] == "payback-1.0"
    assert rec["p90"] < 315                     # a buffered line recovers less than the raw loss minutes

    # 5. History: every run is kept with what it ran on.
    runs = c.get(f"/lines/{lid}/sim-runs").json()["items"]
    assert [r["kind"] for r in runs] == ["what_if", "what_if", "calibration"]
    one = c.get(f"/sim-runs/{run['id']}").json()
    assert one["model_version"] == res["baseline"]["model_version"] and one["proposal_id"] == sensor["id"]
