"""E2E (brief 83): an improvement proposal -> AI proposes a sensor bracket's parameters -> a person edits them ->
fixed DFM rules flag a short slot -> fixed -> the worker builds STEP / STL / GLB / PDF into object storage ->
download -> the person approves. A guard panel carries the fixed "qualified person" note and is never rated.

Geometry is code (build123d); the AI fills values only. FakeLLM, in-memory store stand-ins (services/api/tests),
the real build123d kernel when installed (the worker's ``cad`` extra), otherwise the build step is skipped.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

cad = pytest.importorskip("cad")
needs_kernel = pytest.mark.skipif(not cad.geometry_available(), reason="cad build extra not installed")
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "ai:use"})


class MaintenanceLLM:
    """Scripted, no network: reads the request and the proposal, proposes values with reasons. One value is out
    of range and one reason claims the bracket is safety-rated: the fixed rules drop both."""

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        self.prompts.append(messages[0].text)
        values = [{"name": "sensor_thread", "value": "M18", "reason": "M18 prox named in the request"},
                  {"name": "standoff", "value": 40, "reason": "40 mm standoff asked for"},
                  {"name": "mount_bolt", "value": "M6", "reason": "30x30 profile takes M6 T-nuts"},
                  {"name": "slot_length", "value": 6, "reason": "small adjustment"},
                  {"name": "width", "value": 400, "reason": "wide"},
                  {"name": "thickness", "value": 4, "reason": "This bracket is safety-rated at 4 mm"}]
        return LLMResponse(text=json.dumps({"template": "sensor_bracket", "template_reason": "Prox needs a bracket",
                                            "values": values}), model="fake-model-1", usage=Usage(700, 140))


@pytest.fixture
def env(monkeypatch, tmp_path):
    import jobqueue.client as jc
    import store
    from jobqueue.documents import LocalDocumentStore, configure_documents
    from jobqueue.status import MemoryJobStore, set_store

    from api.routes import cad as cad_routes
    from api.routes import machines, plants
    from cad_fake import install as install_cad
    from proposals_fake import FakeProposals
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "proposals", FakeProposals(db), raising=False)
    repo = install_cad(monkeypatch, db)
    c, who = make_client(plants.router, machines.router, cad_routes.router)   # until main.py has the cad router
    who.current = principal(scopes=SCOPES)
    llm = MaintenanceLLM()
    c.app.dependency_overrides[cad_routes.get_cad_llm] = lambda: llm

    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)
    set_store(MemoryJobStore())
    monkeypatch.setattr(jc, "KINDS", (*jc.KINDS, "build_cad_part"))           # registered by the lead at merge
    from worker import jobs_cad
    monkeypatch.setattr(jobs_cad, "_store_engine", lambda: None)
    jc.set_dispatcher(lambda kind, kwargs: jobs_cad.build_cad_part.apply(kwargs=kwargs))   # inline worker
    yield c, repo, llm, db, docs
    jc.set_dispatcher(None)
    configure_documents(None)
    set_store(None)


def _proposal(c, db):
    import store
    from store import proposals as real
    from v3_harness import FakeSession, TENANT_A, USER_A

    pid = c.post("/plants", json={"name": "Akron Assembly"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 1"}).json()["id"]
    filler = c.post(f"/lines/{lid}/machines", json={"name": "Filler PLC cell"}).json()
    s = FakeSession(TENANT_A, USER_A)
    line = db.get(s, "line", lid)
    return store.proposals.create(s, real.ProposalIn(
        line_id=line.id, machine_id=db.get(s, "machine", filler["id"]).id, loss_key="k", loss_label="Filler · JAM",
        loss_minutes=100, loss_events=2, loss_window_days=7, horizon="short", category="poka_yoke",
        title="Fallen-bottle sensor before the star wheel", what="M18 prox stops the infeed on a fallen bottle",
        why="", inputs={}, result={}, calculator_version="payback-1.0")), filler


@needs_kernel
def test_proposal_to_approved_bracket_with_files(env):
    c, repo, llm, db, docs = env
    prop, filler = _proposal(c, db)

    # AI proposes values only; the fixed rules drop an out-of-range width and a "safety-rated" claim.
    r = c.post("/cad/suggest", json={"proposal_id": str(prop.id),
                                     "request": "bracket for an M18 prox, 40 mm standoff, bolt to 30x30 profile"})
    assert r.status_code == 200, r.text
    sug = r.json()
    assert "Fallen-bottle sensor" in llm.prompts[0] and "30x30 profile" in llm.prompts[0]
    assert sug["template"] == "sensor_bracket" and sug["label"].startswith("AI suggestion")
    assert {d["name"] for d in sug["dropped"]} == {"width", "thickness"}
    params = sug["result"]["parameters"]
    assert (params["sensor_thread"], params["standoff"], params["width"], params["thickness"]) == ("M18", 40, 50, 3)

    # The person keeps it, asks for 10 mm adjustment: the DFM rule says the 6 mm slot is too short.
    params["adjustment_needed"] = 10
    part = c.post("/cad/parts", json={
        "title": "Star wheel fallen-bottle prox bracket", "template": "sensor_bracket", "parameters": params,
        "proposal_id": str(prop.id), "origin": "ai", "model": sug["model"], "request": "M18 prox, 40 mm",
        "ai_reasons": {v["name"]: v["reason"] for v in sug["values"]}}).json()
    assert part["machine_id"] == filler["id"] and part["proposal_title"].startswith("Fallen-bottle")
    failed = [ch for ch in part["checks"] if ch["status"] == "fail"]
    assert [ch["rule_id"] for ch in failed] == ["CAD-SLOT-1"] and failed[0]["source"]
    assert part["can_approve"] is False

    # Fix the slot, build: the worker turns the parameters into STEP, STL, GLB and a PDF drawing.
    params["slot_length"] = 15
    fixed = c.put(f"/cad/parts/{part['id']}", json={"title": part["title"], "parameters": params}).json()
    assert fixed["checks_passed"] is True
    r = c.post(f"/cad/parts/{part['id']}/build")
    assert r.status_code == 202, r.text
    built = c.get(f"/cad/parts/{part['id']}").json()
    assert built["build"]["state"] == "ready", built["build"]
    assert sorted(f["kind"] for f in built["build"]["files"]) == ["glb", "pdf", "step", "stl"]
    assert built["build"]["bbox_mm"] == [50, 50, 70] and built["can_approve"] is True

    step = c.get(f"/cad/parts/{part['id']}/files/step")
    assert step.status_code == 200 and step.content.startswith(b"ISO-10303-21")
    assert c.get(f"/cad/parts/{part['id']}/files/glb").content[:4] == b"glTF"
    pdf = c.get(f"/cad/parts/{part['id']}/files/pdf").content
    assert pdf.startswith(b"%PDF") and b"DRAFT: verify before use" in pdf and b"Quantity" in pdf

    # A person approves; an approved part is frozen.
    ok = c.post(f"/cad/parts/{part['id']}/approve", json={"confirm": True, "note": "Checked on the bench"}).json()
    assert ok["status"] == "approved" and ok["approved_at"]
    assert c.put(f"/cad/parts/{part['id']}", json={"title": "x", "parameters": params}).status_code == 409
    assert [p["id"] for p in c.get("/cad/parts", params={"proposal_id": str(prop.id)}).json()["items"]] == [part["id"]]


@needs_kernel
def test_guard_panel_is_never_rated_and_carries_the_fixed_note(env):
    c, *_ = env
    g = c.post("/cad/parts", json={"title": "Infeed side guard", "template": "guard_panel",
                                   "parameters": {"width": 400, "height": 500, "holes": 4}}).json()
    assert g["is_guard"] and any("qualified person" in n and "risk assessment" in n for n in g["notes"])
    assert c.post(f"/cad/parts/{g['id']}/build").status_code == 202
    pdf = c.get(f"/cad/parts/{g['id']}/files/pdf").content
    assert b"qualified person" in pdf and b"Not a safety-rated part" in pdf
    text = json.dumps(c.get(f"/cad/parts/{g['id']}").json()).lower()
    assert "compliant" not in text.replace("does not make it a compliant guard", "")


def test_checks_work_without_the_geometry_kernel(env):
    c, *_ = env
    r = c.post("/cad/check", json={"template": "guard_panel", "parameters": {"thickness": 2, "bend_radius": 1}})
    assert r.status_code == 200
    assert "CAD-BEND-1" in [ch["rule_id"] for ch in r.json()["checks"] if ch["status"] == "fail"]
