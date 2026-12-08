"""Improvement proposal routes (brief 78) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
The DB-backed repository is covered in packages/store/tests/test_proposals_db.py.
"""
from __future__ import annotations

import json
from uuid import uuid4

import pytest
import store
from kpis_fake import FakeKpis, FakeRiskScores
from proposals_fake import FakeProposals

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.proposals import MachineFacts, Source
from api.routes import kpis as kpi_routes
from api.routes import proposals as routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

END = "2026-12-01T00:00:00Z"
STOPS = (
    "Start Time,End Time,Machine,Line,Reason Code,Reason,Category\n"
    "2026-11-28 06:40,2026-11-28 07:20,Filler PLC cell,Filler line 1,JAM,Bottle jam at infeed,Unplanned\n"
    "2026-11-29 06:40,2026-11-29 07:20,Filler PLC cell,Filler line 1,JAM,Bottle jam at infeed,Unplanned\n"
    "2026-11-29 09:00,2026-11-29 09:30,Filler PLC cell,Filler line 1,CIP,Clean in place,Planned\n"
    "2026-11-30 10:15,2026-11-30 10:35,Cap press,Filler line 1,TRQ,Cap torque fault,Unplanned\n"
).encode()
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "ai:use"})


def opt(**kw):
    o = {"category": "fix", "title": "Realign the infeed guide rails", "what": "Set the rail gap and lock it.",
         "why": "Two jams at the infeed in the window.", "risks": ["Other bottle formats"],
         "sources": ["loss", "wo:WO-1001"], "labour_hours": [4, 6], "install_downtime_minutes": [30, 60]}
    o.update(kw)
    return o


def reply(*options):
    return LLMResponse(text=json.dumps({"options": list(options)}), model="fake-model-1", usage=Usage(800, 150))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "kpis", FakeKpis(db), raising=False)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    repo = FakeProposals(db)
    monkeypatch.setattr(store, "proposals", repo, raising=False)
    client, who = make_client(routes.router, kpi_routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    line = db.insert(s, "line", plant_id="p", name="Filler line 1")
    filler = store.machines.create(s, line.id, "Filler PLC cell", downtime_cost_per_hour=1200)
    press = store.machines.create(s, line.id, "Cap press")
    r = client.post("/kpis/import", files={"file": ("stops.csv", STOPS, "text/csv")})
    assert r.status_code == 200 and r.json()["matched_rows"] == 4, r.text
    state = {"llm": None}
    app = client.app

    def facts(sess, machine_id, reason_code):
        m = store.machines.get(sess, machine_id)
        srcs = (Source("wo:WO-1001", "work_order", "Work order WO-1001 (2026-11-02)", "Replaced star wheel guide"),)
        return m, MachineFacts(str(machine_id), m.name, sources=srcs if m.name.startswith("Filler") else ())

    app.dependency_overrides[routes.get_proposals_llm] = lambda: state["llm"]
    app.dependency_overrides[routes.get_facts_loader] = lambda: facts
    return client, who, repo, state, {"line": line.id, "filler": filler.id, "press": press.id}


def gen(client, line, **body):
    body = {"end": END, "days": 7, **body}
    return client.post(f"/lines/{line}/proposals/generate", json=body)


def test_generate_makes_cited_drafts_with_payback_from_the_rules(env):
    client, _, repo, state, ids = env
    llm = FakeLLM([
        reply(opt(), opt(category="automation", title="Servo infeed", what="Servo infeed with format change.",
                         sources=["loss"], labour_hours=[40, 80], install_downtime_minutes=[240, 480]),
              opt(title="Costs $500, cheap fix")),           # states money: dropped by the post-check
        reply(opt(category="pm_change", title="Check cap torque head weekly", sources=["loss"],
                  labour_hours=None, install_downtime_minutes=None)),
    ])
    state["llm"] = llm
    r = gen(client, ids["line"], labour_rate_per_hour=50)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["ai_status"] == "ok" and len(b["items"]) == 3 and len(llm.calls) == 2
    first = b["losses"][0]
    assert (first["loss"]["machine_name"], first["loss"]["minutes"], first["proposals"]) == ("Filler PLC cell", 80, 2)
    assert first["dropped"] == ["Costs $500, cheap fix: states money; the payback calculator does the money"]
    fix = b["items"][0]
    assert (fix["horizon"], fix["category"], fix["status"], fix["origin"]) == ("short", "fix", "draft", "ai")
    assert [s["id"] for s in fix["sources"]] == ["loss", "wo:WO-1001"]
    assert "estimated" in fix["label"]
    # money: inputs from the loss data and the plant-entered machine downtime cost; computed by rules.payback
    i = fix["inputs"]
    assert i["loss_minutes_per_week"] == 80 and i["value"]["method"] == "flat" and i["value"]["rate_per_minute"] == 20
    assert i["labour_hours"] == {"low": 4, "high": 6} and i["parts_cost"] is None
    assert i["expected_reduction"] == {"low": 0.3, "high": 0.6}        # category default, editable
    p = fix["payback"]
    assert p["recovered_minutes_per_week"] == {"low": 24, "high": 48}
    assert p["one_time_cost"] is None and p["payback_months"] is None  # parts cost not entered yet
    assert any("parts cost" in w for w in p["warnings"])
    assert fix["calculator_version"] == p["calculator_version"] == "payback-1.0"
    long = b["items"][1]
    assert long["horizon"] == "long" and long["loss"]["machine_href"] == f"/machines/{ids['filler']}"
    press = b["items"][2]
    assert press["loss"]["machine_name"] == "Cap press" and press["inputs"]["value"] is None  # no cost entered
    listed = client.get(f"/lines/{ids['line']}/proposals").json()
    assert [x["id"] for x in listed["items"]] == [x["id"] for x in b["items"]]
    assert listed["calculator_version"] == "payback-1.0" and "payback" in listed["source"].lower()


def test_plant_value_overrides_and_editing_inputs_recomputes(env):
    client, _, _, state, ids = env
    state["llm"] = FakeLLM([reply(opt())])
    value = {"method": "margin", "margin_per_unit": 0.5, "units_per_minute": 40}
    b = gen(client, ids["line"], max_losses=1, value=value).json()
    pid = b["items"][0]["id"]
    assert b["items"][0]["payback"]["value_per_minute"] == 20
    inputs = dict(b["items"][0]["inputs"], parts_cost={"low": 1500, "high": 2500}, labour_rate_per_hour=60)
    r = client.put(f"/proposals/{pid}/inputs", json=inputs)
    assert r.status_code == 200, r.text
    p = r.json()["payback"]
    # one-time: parts 1500..2500 + labour 4..6 h x 60 + install 30..60 min x 20
    assert p["one_time_cost"] == {"low": 1500 + 240 + 600, "high": 2500 + 360 + 1200}
    assert p["payback_months"]["low"] is not None and p["net_3yr"]["high"] > p["net_3yr"]["low"]
    assert p["is_estimate"] and "One-time cost" in p["formula"]["one_time_cost"]
    # bad input is a clean 422, nothing stored
    bad = dict(inputs, expected_reduction={"low": 0.2, "high": 2})
    r = client.put(f"/proposals/{pid}/inputs", json=bad)
    assert r.status_code == 422 and "expected reduction" in r.json()["error"]["message"]
    assert client.get(f"/proposals/{pid}").json()["inputs"]["expected_reduction"]["high"] == 0.6


def test_calculator_endpoint_is_stateless(env):
    client, *_ = env
    body = {"parts_cost": {"low": 2000, "high": 2000}, "labour_hours": {"low": 8, "high": 8},
            "labour_rate_per_hour": 60, "install_downtime_minutes": {"low": 60, "high": 60},
            "loss_minutes_per_week": 120, "expected_reduction": {"low": 0.5, "high": 0.5},
            "value": {"method": "flat", "rate_per_minute": 10}}
    r = client.post("/payback/calculate", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["net_3yr"] == {"low": 86920, "high": 86920} and r.json()["payback_months"]["low"] == 1.2
    assert client.post("/payback/calculate", json={**body, "weeks_per_year": 99}).status_code == 422
    assert client.post("/payback/calculate", json={**body, "surprise": 1}).status_code == 422


def test_accept_reject_history_and_work_order(env):
    client, _, repo, state, ids = env
    state["llm"] = FakeLLM([reply(opt(), opt(category="retrofit", title="Retrofit infeed", sources=["loss"]))])
    items = gen(client, ids["line"], max_losses=1).json()["items"]
    a, b = items[0]["id"], items[1]["id"]
    assert client.post(f"/proposals/{a}/work-order").status_code == 409          # draft: not yet
    r = client.post(f"/proposals/{a}/status", json={"status": "accepted", "reason": "Quick win"})
    assert r.status_code == 200 and r.json()["status"] == "accepted"
    w = client.post(f"/proposals/{a}/work-order").json()
    assert w["work_order_external_id"].startswith("PROP-") and repo.work_orders[0]["machine_id"] == ids["filler"]
    assert client.post(f"/proposals/{a}/work-order").json()["work_order_id"] == w["work_order_id"]
    assert len(repo.work_orders) == 1
    assert client.post(f"/proposals/{a}/status", json={"status": "done"}).json()["status"] == "done"
    h = client.get(f"/proposals/{a}").json()["history"]
    assert [(x["from_status"], x["to_status"]) for x in h] == [(None, "draft"), ("draft", "accepted"),
                                                              ("accepted", "done")]
    assert h[1]["reason"] == "Quick win"
    assert client.post(f"/proposals/{b}/status", json={"status": "rejected"}).status_code == 422  # say why
    assert client.post(f"/proposals/{b}/status", json={"status": "rejected", "reason": "Line is replaced in 2027"}
                       ).json()["status"] == "rejected"
    assert client.post(f"/proposals/{b}/status", json={"status": "done"}).status_code == 409
    assert client.get(f"/lines/{ids['line']}/proposals", params={"status": "rejected"}).json()["items"][0]["id"] == b


def test_top_opportunity(env):
    client, _, _, state, ids = env
    assert client.get("/proposals/top").json() == {"proposal": None, "href": None}
    state["llm"] = FakeLLM([reply(opt(), opt(category="poka_yoke", title="Fallen-bottle sensor"))])
    items = gen(client, ids["line"], max_losses=1).json()["items"]
    base = items[0]["inputs"]
    client.put(f"/proposals/{items[0]['id']}/inputs", json=dict(base, parts_cost={"low": 9000, "high": 9000}))
    client.put(f"/proposals/{items[1]['id']}/inputs", json=dict(base, parts_cost={"low": 300, "high": 300}))
    top = client.get("/proposals/top").json()
    assert top["proposal"]["id"] == items[1]["id"]
    assert top["href"] == f"/lines/{ids['line']}/proposals#{items[1]['id']}"


def test_without_ai_provider_no_drafts_and_a_clear_status(env):
    client, _, _, state, ids = env
    b = gen(client, ids["line"]).json()
    assert b["ai_status"] == "not_configured" and b["items"] == []
    assert [x["ai_status"] for x in b["losses"]] == ["not_configured", "not_configured"]


def test_no_losses_in_window(env):
    client, _, _, state, ids = env
    state["llm"] = FakeLLM([])
    b = gen(client, ids["line"], end="2026-10-01T00:00:00Z").json()
    assert b["ai_status"] == "no_losses" and b["losses"] == []


def test_tenant_isolation(env):
    client, who, _, state, ids = env
    state["llm"] = FakeLLM([reply(opt())])
    pid = gen(client, ids["line"], max_losses=1).json()["items"][0]["id"]
    who.current = principal(TENANT_B, USER_B, scopes=SCOPES)
    assert gen(client, ids["line"]).status_code == 404
    assert client.get(f"/lines/{ids['line']}/proposals").status_code == 404
    assert client.get(f"/proposals/{pid}").status_code == 404
    assert client.post(f"/proposals/{pid}/status", json={"status": "accepted"}).status_code == 404
    assert client.get("/proposals/top").json()["proposal"] is None


@pytest.mark.parametrize("method,path,scope", [
    ("get", f"/lines/{uuid4()}/proposals", "plant:read"),
    ("post", f"/lines/{uuid4()}/proposals/generate", "ai:use"),
    ("get", "/proposals/top", "plant:read"),
    ("get", f"/proposals/{uuid4()}", "plant:read"),
    ("put", f"/proposals/{uuid4()}/inputs", "plant:write"),
    ("post", f"/proposals/{uuid4()}/status", "plant:write"),
    ("post", f"/proposals/{uuid4()}/work-order", "plant:write"),
    ("post", "/payback/calculate", "plant:read"),
])
def test_scopes(method, path, scope):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(routes.router)
    others = SCOPES - {scope}

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=others)
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    app.dependency_overrides[routes.get_proposals_llm] = lambda: None
    c = TestClient(app, raise_server_exceptions=False)
    r = c.get(path) if method == "get" else getattr(c, method)(path, json={})
    assert r.status_code == 403, (path, r.status_code, r.text)


def test_generate_needs_write_scope_too(env):
    client, who, *_ = env
    ids = env[4]
    who.current = principal(scopes=SCOPES - {"plant:write"})
    assert gen(client, ids["line"]).status_code == 403


def test_real_facts_loader_degrades_on_a_bare_store(env):
    """The production loader reads work orders, parts, drift and manual pages best effort: on a store with
    none of them it still returns the machine with no sources, never an error."""
    client, *_ = env
    ids = env[4]
    s = FakeSession(TENANT_A, USER_A)
    machine, facts = routes.load_machine_facts(s, ids["filler"], "JAM")
    assert machine.name == "Filler PLC cell" and facts.sources == ()
    with pytest.raises(store.StoreNotFound):
        routes.load_machine_facts(FakeSession(TENANT_B, USER_B), ids["filler"], "JAM")
