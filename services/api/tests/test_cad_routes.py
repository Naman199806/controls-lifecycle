"""CAD part routes (brief 83) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
The DB-backed repository is covered in packages/store/tests/test_cad_parts_db.py, the build in the worker.
"""
from __future__ import annotations

import json
import pytest

cad = pytest.importorskip("cad")

import store  # noqa: E402
from cad_fake import install as install_cad  # noqa: E402
from proposals_fake import FakeProposals  # noqa: E402
from store import proposals as real_proposals  # noqa: E402

from ai.core.fake import FakeLLM  # noqa: E402
from ai.core.llm import LLMResponse, Usage  # noqa: E402
from api.routes import cad as routes  # noqa: E402

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal  # noqa: E402,E501

SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})
FILES = {k: {"ref": f"cad/x/p.{k}", "bytes": 3, "sha256": "ab"} for k in ("step", "stl", "glb", "pdf")}


def reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-model-1", usage=Usage(600, 90))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    props = FakeProposals(db)
    monkeypatch.setattr(store, "proposals", props, raising=False)
    repo = install_cad(monkeypatch, db)
    client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    state = {"llm": None}
    client.app.dependency_overrides[routes.get_cad_llm] = lambda: state["llm"]
    return client, who, repo, db, state


def save(client, **body):
    body = {"title": "Infeed prox bracket", "template": "sensor_bracket", **body}
    return client.post("/cad/parts", json=body)


def built(repo, part_id):
    s = FakeSession(TENANT_A, USER_A)
    cur = repo.get(s, part_id)
    repo.record_build(s, cur.id, built_hash=cur.params_hash, files=FILES, info={"volume_mm3": 12.5,
                                                                                 "bbox_mm": [50, 50, 70]})


def test_templates_list_typed_parameters_rules_and_fixed_notes(env):
    client, *_ = env
    r = client.get("/cad/templates")
    assert r.status_code == 200, r.text
    body = r.json()
    keys = [t["key"] for t in body["items"]]
    assert keys == ["sensor_bracket", "mounting_plate", "sensor_clamp", "guard_panel", "v_block"]
    bracket = body["items"][0]
    standoff = next(p for p in bracket["params"] if p["name"] == "standoff")
    assert (standoff["unit"], standoff["min"], standoff["max"]) == ("mm", 10, 200)
    guard = next(t for t in body["items"] if t["key"] == "guard_panel")
    assert guard["is_guard"] and any("qualified person" in n for n in guard["notes"])
    assert all("DRAFT: verify before use" in t["notes"][0] for t in body["items"])
    assert {r["id"] for r in body["rules"]} >= {"CAD-HOLE-2", "CAD-BEND-1", "CAD-SLOT-1"}
    assert all(r["source"] for r in body["rules"])
    assert body["checks_version"] == cad.CHECKS_VERSION


def test_check_returns_failures_with_sources_and_422_for_bad_parameters(env):
    client, *_ = env
    r = client.post("/cad/check", json={"template": "sensor_bracket",
                                        "parameters": {"slot_length": 5, "adjustment_needed": 10}})
    assert r.status_code == 200
    body = r.json()
    assert body["passed"] is False and body["parameters"]["standoff"] == 40
    failed = [c for c in body["checks"] if c["status"] == "fail"]
    assert [c["rule_id"] for c in failed] == ["CAD-SLOT-1"] and failed[0]["source"]
    assert any(d["text"] == "Ø20 mm" for d in body["dimensions"])
    r = client.post("/cad/check", json={"template": "sensor_bracket", "parameters": {"standoff": 5, "colour": "red"}})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "CAD_PARAMS_INVALID"
    assert {e["param"] for e in err["details"]["errors"]} == {"standoff", "colour"}
    assert client.post("/cad/check", json={"template": "rocket"}).status_code == 422


def test_suggest_fills_parameters_only_and_drops_out_of_range_values(env):
    client, _, _, _, state = env
    state["llm"] = FakeLLM([reply({"template": "sensor_bracket", "template_reason": "An M18 prox",
                                   "values": [{"name": "sensor_thread", "value": "M18", "reason": "M18 prox"},
                                              {"name": "standoff", "value": 40, "reason": "40 mm standoff"},
                                              {"name": "width", "value": 500, "reason": "wide"}]})])
    r = client.post("/cad/suggest", json={"request": "bracket for an M18 prox, 40 mm standoff, bolt to 30x30 profile"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ai_status"] == "ok" and body["template"] == "sensor_bracket" and body["label"].startswith("AI")
    assert [(v["name"], v["value"]) for v in body["values"]] == [("sensor_thread", "M18"), ("standoff", 40)]
    assert body["dropped"][0]["name"] == "width" and "range" in body["dropped"][0]["reason"]
    assert body["result"]["parameters"]["width"] == 50 and body["result"]["passed"] is True


def test_suggest_without_a_provider_or_a_request(env):
    client, *_ = env
    r = client.post("/cad/suggest", json={"request": "a plate", "template": "mounting_plate"})
    assert r.status_code == 200 and r.json()["ai_status"] == "not_configured" and not r.json()["values"]
    assert r.json()["result"]["parameters"]["length"] == 120          # the chosen template's defaults to edit
    assert client.post("/cad/suggest", json={"request": " "}).status_code == 422


def test_suggest_from_a_proposal_uses_its_text_and_links_the_part(env):
    client, _, repo, db, state = env
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Filler line 1")
    m = store.machines.create(s, line.id, "Filler PLC cell")
    prop = store.proposals.create(s, real_proposals.ProposalIn(
        line_id=line.id, machine_id=m.id, loss_key="k", loss_label="Filler · JAM", loss_minutes=100, loss_events=2,
        loss_window_days=7, horizon="short", category="poka_yoke", title="Fallen-bottle sensor before the star wheel",
        what="Photo eye on an M18 bracket stops the infeed", why="", inputs={}, result={},
        calculator_version="payback-1.0"))
    llm = FakeLLM([reply({"template": "sensor_bracket", "values": []})])
    state["llm"] = llm
    r = client.post("/cad/suggest", json={"proposal_id": str(prop.id)})
    assert r.status_code == 200 and "Fallen-bottle sensor" in llm.calls[0]["messages"][0].text
    r = save(client, proposal_id=str(prop.id), origin="ai", ai_reasons={"standoff": "40 mm", "nope": "x"},
             model="fake-model-1", request="from proposal")
    assert r.status_code == 201, r.text
    part = r.json()
    assert part["proposal_title"].startswith("Fallen-bottle") and part["machine_id"] == str(m.id)
    assert part["machine_href"] == f"/machines/{m.id}" and part["ai_reasons"] == {"standoff": "40 mm"}
    listed = client.get("/cad/parts", params={"proposal_id": str(prop.id)}).json()["items"]
    assert [p["id"] for p in listed] == [part["id"]]


def test_save_recomputes_checks_server_side_and_blocks_approval_until_built(env):
    client, _, repo, *_ = env
    r = save(client, parameters={"sensor_thread": "M12", "quantity": 4})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["status"] == "draft" and p["checks_passed"] is True and p["quantity"] == 4
    assert p["parameters"]["sensor_thread"] == "M12" and p["template_version"] == "1"
    assert p["label"].startswith("Entered by a person") and p["ai_reasons"] == {}
    assert p["can_approve"] is False and "Build the files" in p["approve_blockers"][0]
    assert p["build"]["state"] == "none" and p["build"]["files"] == []
    r = client.post(f"/cad/parts/{p['id']}/approve", json={"confirm": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "STORE_INVALID_TRANSITION"
    built(repo, p["id"])
    got = client.get(f"/cad/parts/{p['id']}").json()
    assert got["can_approve"] is True and got["build"]["volume_mm3"] == 12.5
    assert [f["href"] for f in got["build"]["files"]][0] == f"/cad/parts/{p['id']}/files/glb"
    assert client.post(f"/cad/parts/{p['id']}/approve", json={"confirm": False}).status_code == 422
    r = client.post(f"/cad/parts/{p['id']}/approve", json={"confirm": True, "note": "Checked on the bench"})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["approved_by"] == USER_A
    r = client.put(f"/cad/parts/{p['id']}", json={"title": "x", "parameters": {}})
    assert r.status_code == 409


def test_failed_checks_block_approval_and_editing_drops_stale_files(env):
    client, _, repo, *_ = env
    p = save(client, parameters={"slot_length": 5, "adjustment_needed": 10}).json()
    assert p["checks_passed"] is False and "1 DFM check failed" in p["approve_blockers"][0]
    built(repo, p["id"])
    r = client.post(f"/cad/parts/{p['id']}/approve", json={"confirm": True})
    assert r.status_code == 409
    r = client.put(f"/cad/parts/{p['id']}", json={"title": "Bracket v2", "parameters": {"slot_length": 15,
                                                                                      "adjustment_needed": 10}})
    assert r.status_code == 200
    upd = r.json()
    assert upd["checks_passed"] is True and upd["build"]["state"] == "none" and upd["build"]["files"] == []
    bad = client.put(f"/cad/parts/{p['id']}", json={"title": "x", "parameters": {"thickness": 99}})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "CAD_PARAMS_INVALID"


def test_build_queues_a_job_and_records_its_id(env, monkeypatch):
    import jobqueue.client as jc

    client, _, repo, *_ = env
    p = save(client).json()
    monkeypatch.setattr(jc, "KINDS", (*jc.KINDS, "build_cad_part"))     # lead registers the kind at merge
    sent = []
    jc.set_dispatcher(lambda kind, kwargs: sent.append((kind, kwargs)))
    try:
        r = client.post(f"/cad/parts/{p['id']}/build")
    finally:
        jc.set_dispatcher(None)
    assert r.status_code == 202, r.text
    job = r.json()["job_id"]
    assert sent[0][0] == "build_cad_part" and sent[0][1]["part_id"] == p["id"] and sent[0][1]["user_id"] == USER_A
    got = client.get(f"/cad/parts/{p['id']}").json()
    assert got["build"]["state"] == "queued" and got["build"]["job_id"] == job
    assert "being built" in got["approve_blockers"][0]


def test_build_without_the_job_kind_is_503_and_says_why(env, monkeypatch):
    import jobqueue.client as jc

    client, *_ = env
    p = save(client).json()
    monkeypatch.setattr(jc, "KINDS", tuple(k for k in jc.KINDS if k != "build_cad_part"))
    r = client.post(f"/cad/parts/{p['id']}/build")
    assert r.status_code == 503
    assert client.get(f"/cad/parts/{p['id']}").json()["build"]["error_code"] == "CAD_BUILD_UNAVAILABLE"


def test_download_serves_stored_files_only_when_current(env, tmp_path):
    from jobqueue.documents import LocalDocumentStore, configure_documents

    client, _, repo, *_ = env
    p = save(client, title="Infeed prox bracket").json()
    assert client.get(f"/cad/parts/{p['id']}/files/step").status_code == 404
    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)
    try:
        for k in FILES:
            docs.put(FILES[k]["ref"], TENANT_A, b"ISO-10303-21;" if k == "step" else b"x")
        built(repo, p["id"])
        r = client.get(f"/cad/parts/{p['id']}/files/step")
        assert r.status_code == 200 and r.content.startswith(b"ISO-10303-21")
        assert r.headers["content-type"] == "application/step"
        assert 'filename="infeed-prox-bracket.step"' in r.headers["content-disposition"]
        assert client.get(f"/cad/parts/{p['id']}/files/glb").headers["content-type"] == "model/gltf-binary"
        assert client.get(f"/cad/parts/{p['id']}/files/dwg").status_code == 422
    finally:
        configure_documents(None)


def test_tenants_are_isolated(env):
    client, who, *_ = env
    p = save(client).json()
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get(f"/cad/parts/{p['id']}").status_code == 404
    assert client.get("/cad/parts").json()["items"] == []
    assert client.post(f"/cad/parts/{p['id']}/approve", json={"confirm": True}).status_code == 404


def test_no_response_calls_a_part_safe_or_compliant(env):
    client, _, repo, *_ = env
    for key in ("guard_panel", "sensor_bracket"):
        p = save(client, template=key, title=f"Test {key}").json()
        text = json.dumps(p).lower()
        assert "safety-rated" not in text.replace("not a safety-rated part", "")
        assert "compliant" not in text.replace("does not make it a compliant guard", "")


def test_routes_declare_their_scopes():
    want = {("GET", "/cad/templates"): "plant:read", ("POST", "/cad/check"): "plant:read",
            ("POST", "/cad/suggest"): "ai:use", ("POST", "/cad/parts"): "plant:write",
            ("GET", "/cad/parts"): "plant:read", ("PUT", "/cad/parts/{part_id}"): "plant:write",
            ("POST", "/cad/parts/{part_id}/build"): "plant:write",
            ("GET", "/cad/parts/{part_id}/files/{kind}"): "plant:read",
            ("POST", "/cad/parts/{part_id}/approve"): "plant:write"}
    got = {}
    for r in routes.router.routes:
        for dep in r.dependant.dependencies:
            if dep.name == "principal":
                scope = dep.call.__closure__ and next(
                    (c.cell_contents for c in dep.call.__closure__ if isinstance(c.cell_contents, str)), None)
                for m in r.methods:
                    got[(m, r.path)] = scope
    assert {k: got.get(k) for k in want} == want
