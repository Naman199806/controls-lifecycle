"""Parts sourcing routes (brief 98) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app. The DB-backed
repository is covered in packages/store/tests/test_sourcing_db.py.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import unquote

import pytest
import store
from sourcing_fake import FakeSourcing

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import sourcing as routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global TODAY
    TODAY = datetime.now(timezone.utc).date()  # the API dates in UTC; local date breaks near midnight


REPLY = ("Hi, we can do 1756-L61/B, factory refurbished, $1,240.00 each, 2 in stock. Lead time 2 weeks. "
         "Warranty: 2 years. Certificate of conformance supplied. Valid until 2027-01-31.")


def reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-model-1", usage=Usage(500, 200))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo = FakeSourcing(db)
    monkeypatch.setattr(store, "sourcing", repo, raising=False)
    client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    plant = db.insert(s, "plant", name="Akron")
    line = db.insert(s, "line", plant_id=plant.id, name="Pack line 4")
    other = db.insert(s, "line", plant_id=plant.id, name="Pack line 5")
    m = store.machines.create(s, line.id, "Palletizing robot")
    state = {"llm": None}
    client.app.dependency_overrides[routes.get_sourcing_llm] = lambda: state["llm"]
    sup = {}
    for body in ({"name": "Northline Automation", "kind": "authorized", "authorized_for": ["Rockwell Automation"],
                  "email": "rfq@northline.example", "contact_name": "Dana"},
                 {"name": "Phoenix Rebuild", "kind": "refurbisher", "conditions": ["refurbished"],
                  "email": "quotes@phoenix.example"},
                 {"name": "Second Life Surplus", "kind": "surplus", "conditions": ["surplus", "used"]}):
        r = client.post("/sourcing/suppliers", json=body)
        assert r.status_code == 201, r.text
        sup[body["name"].split()[0].lower()] = r.json()["id"]
    return client, who, repo, state, {"plant": plant.id, "line": line.id, "other": other.id, "machine": m.id,
                                      "sup": sup}


def new_rfq(client, ids, **kw):
    body = {"line_id": str(ids["line"]), "machine_id": str(ids["machine"]), "source": "spares",
            "source_ref": "1756-L61/B",
            "lines": [{"catalog_number": "1756-l61/b", "quantity": 2, "manufacturer": "Rockwell Automation",
                       "need_by": (TODAY + timedelta(days=21)).isoformat(),
                       "conditions_allowed": ["new", "refurbished", "surplus"]},
                      {"catalog_number": "440R-S12R2", "quantity": 1, "safety_part": True,
                       "manufacturer": "Rockwell Automation", "conditions_allowed": ["new", "surplus"]}],
            "supplier_ids": list(ids["sup"].values())}
    body.update(kw)
    r = client.post("/sourcing/rfqs", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_suppliers_and_policy(env):
    client, *_ = env
    names = [x["name"] for x in client.get("/sourcing/suppliers").json()["items"]]
    assert names == ["Northline Automation", "Phoenix Rebuild", "Second Life Surplus"]
    assert client.post("/sourcing/suppliers", json={"name": "northline automation", "kind": "other"}).status_code == 422
    assert client.post("/sourcing/suppliers", json={"name": "X", "kind": "pirate"}).status_code == 422
    sid = env[4]["sup"]["second"]
    r = client.put(f"/sourcing/suppliers/{sid}", json={"name": "Second Life Surplus", "kind": "surplus",
                                                       "conditions": ["used"], "active": False})
    assert r.status_code == 200 and r.json()["active"] is False
    assert len(client.get("/sourcing/suppliers?active_only=true").json()["items"]) == 2
    p = client.get("/sourcing/policy").json()
    assert p["conditions"] == ["new", "surplus", "refurbished", "used"]
    assert any(x["code"] == "unknown_source_safety" and "13849" in x["source"] for x in p["rules"])
    assert "no orders" in p["notice"]


def test_create_rfq_messages_and_sent(env):
    client, _, _, _, ids = env
    rfq = new_rfq(client, ids)
    assert rfq["status"] == "draft" and rfq["line_name"] == "Pack line 4" and rfq["ref"].startswith("RFQ-")
    assert rfq["title"] == "Quotes for 1756-l61/b and 1 more"
    assert [ln["catalog_number"] for ln in rfq["lines"]] == ["1756-L61/B", "440R-S12R2"]
    assert rfq["lines"][0]["comparison"]["quotes"] == [] and "no orders" in rfq["notice"]
    msgs = client.get(f"/sourcing/rfqs/{rfq['id']}/messages").json()
    assert "own mail" in msgs["notice"]
    north = next(m for m in msgs["items"] if m["supplier_name"] == "Northline Automation")
    assert north["to"] == "rfq@northline.example" and north["subject"].startswith(f"Request for quote {rfq['ref']}")
    assert north["body"].startswith("Hello Dana,") and "1. 1756-L61/B (Rockwell Automation)" in north["body"]
    assert "Safety part: please confirm traceability" in north["body"]
    assert "not a purchase order" in north["body"]
    assert north["mailto"].startswith("mailto:rfq@northline.example?subject=")
    assert "Needed by: " in unquote(north["mailto"])
    surplus = next(m for m in msgs["items"] if m["supplier_name"] == "Second Life Surplus")
    assert surplus["to"] is None and surplus["mailto"] is None      # no address: the buyer copies the text
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/sent", json={"supplier_id": ids["sup"]["northline"]})
    assert r.status_code == 200 and r.json()["status"] == "sent"
    sent = {x["supplier_name"]: x["sent_at"] for x in r.json()["recipients"]}
    assert sent["Northline Automation"] is not None and sent["Phoenix Rebuild"] is None


def test_line_first_lists_and_plant_rollup(env):
    client, _, _, _, ids = env
    rfq = new_rfq(client, ids)
    new_rfq(client, ids, title="Second RFQ")
    got = client.get(f"/lines/{ids['line']}/sourcing").json()
    assert got["line_name"] == "Pack line 4" and [x["id"] for x in got["items"]][0] == rfq["id"]
    assert got["counts"]["draft"] == 2 and got["on_order"] == []
    assert client.get(f"/lines/{ids['other']}/sourcing").json()["items"] == []
    roll = client.get(f"/plants/{ids['plant']}/sourcing").json()
    by = {x["line_name"]: x for x in roll["lines"]}
    assert by["Pack line 4"]["counts"]["draft"] == 2 and by["Pack line 5"]["counts"]["draft"] == 0
    assert by["Pack line 4"]["href"] == f"/sourcing?line={ids['line']}" and roll["totals"]["draft"] == 2
    # machine must be on the RFQ's line
    r = client.post("/sourcing/rfqs", json={"line_id": str(ids["other"]), "machine_id": str(ids["machine"]),
                                            "lines": [{"catalog_number": "X", "quantity": 1}],
                                            "supplier_ids": [ids["sup"]["northline"]]})
    assert r.status_code == 422


def test_extract_confirm_compare_and_decide(env):
    client, _, repo, state, ids = env
    rfq = new_rfq(client, ids)
    l1 = rfq["lines"][0]["id"]
    state["llm"] = llm = FakeLLM([reply({"quotes": [{
        "catalog_number": {"value": "1756-L61/B", "quote": "1756-L61/B"},
        "condition": {"value": "refurbished", "quote": "factory refurbished"},
        "unit_price": {"value": 1240, "quote": "$1,240.00 each"},
        "currency": {"value": "USD", "quote": "$1,240.00 each"},
        "lead_time_days": {"value": 14, "quote": "Lead time 2 weeks"},
        "warranty_months": {"value": 24, "quote": "Warranty: 2 years"},
        "traceable": {"value": True, "quote": "Certificate of conformance supplied"},
        "quantity_available": {"value": 5, "quote": "2 in stock"},         # wrong number: dropped
    }]})])
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/quotes/extract",
                    json={"supplier_id": ids["sup"]["phoenix"], "text": REPLY})
    assert r.status_code == 201, r.text
    ex = r.json()
    assert ex["ai_status"] == "ok" and ex["label"].startswith("AI extraction") and ex["unmatched"] == 0
    assert [d["field"] for d in ex["dropped"]] == ["quantity_available"]
    q = ex["quotes"][0]
    assert q["status"] == "extracted" and q["rfq_line_id"] == l1 and q["unit_price"] == "1240"
    assert q["cited"]["unit_price"]["quote"] == "$1,240.00 each" and q["quantity_available"] is None
    assert "<supplier_reply>" in llm.calls[0]["messages"][0].text
    got = client.get(f"/sourcing/rfqs/{rfq['id']}").json()
    assert got["status"] == "quoting"
    cmp = got["lines"][0]["comparison"]
    assert cmp["cheapest_acceptable"] is None
    assert "not_confirmed" in {f["code"] for f in cmp["quotes"][0]["flags"]}
    # choosing an unconfirmed quote is refused by the rules
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/decisions",
                    json={"rfq_line_id": l1, "quote_id": q["id"], "reason": "cheap"})
    assert r.status_code == 422 and "Confirm" in r.json()["detail"]
    # the buyer confirms (fixing the quantity) and types a second quote from the distributor
    r = client.post(f"/sourcing/quotes/{q['id']}/confirm", json={**{k: q[k] for k in (
        "catalog_number", "condition", "unit_price", "currency", "lead_time_days", "warranty_months", "traceable",
        "valid_until")}, "quantity_available": 2})
    assert r.status_code == 200 and r.json()["status"] == "confirmed" and r.json()["source_text"] == REPLY
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/quotes", json={
        "rfq_line_id": l1, "supplier_id": ids["sup"]["northline"], "catalog_number": "1756-L61/B",
        "condition": "new", "unit_price": "2100", "currency": "USD", "lead_time_days": 3, "warranty_months": 12,
        "quantity_available": 2})
    assert r.status_code == 201 and r.json()["status"] == "confirmed"
    dist = r.json()["id"]
    cmp = client.get(f"/sourcing/rfqs/{rfq['id']}").json()["lines"][0]["comparison"]
    assert cmp["cheapest_acceptable"] == q["id"] and cmp["fastest_acceptable"] == dist
    by = {x["quote_id"]: x for x in cmp["quotes"]}
    assert by[q["id"]]["total_price"] == "2480.00" and by[dist]["authorized"] is True
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/decisions",
                    json={"rfq_line_id": l1, "quote_id": q["id"], "reason": "Cheapest acceptable, arrives in time",
                          "work_order_ref": "WO-4471"})
    assert r.status_code == 201, r.text
    body = r.json()
    dec = body["lines"][0]["decision"]
    assert dec["status"] == "on_order" and dec["work_order_ref"] == "WO-4471" and dec["policy_version"]
    assert dec["expected_on"] == (TODAY + timedelta(days=14)).isoformat()
    assert body["status"] == "quoting"                              # the safety line is still open
    stored = next(iter(repo.decisions.values()))
    assert stored.comparison["cheapest_acceptable"] == q["id"]      # the comparison is kept with the decision
    # on order shows for the spares / lifecycle views and on the line
    oo = client.post("/sourcing/on-order", json={"catalog_numbers": ["1756-L61", "9999"]}).json()
    assert oo["parts"][0]["catalog_number"] == "1756-L61/B" and oo["parts"][0]["quantity"] == 2
    assert oo["parts"][0]["items"][0]["label"].startswith("On order: 2 from Phoenix Rebuild")
    assert client.get(f"/lines/{ids['line']}/sourcing").json()["on_order"][0]["href"] == f"/sourcing/{rfq['id']}"
    # a chosen quote is frozen; cancelling the decision needs a reason and reopens the line
    assert client.post(f"/sourcing/quotes/{q['id']}/withdraw").status_code == 409
    assert client.post(f"/sourcing/decisions/{dec['id']}/status", json={"status": "cancelled"}).status_code == 422
    r = client.post(f"/sourcing/decisions/{dec['id']}/status", json={"status": "cancelled", "reason": "Sold out"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert client.post("/sourcing/on-order", json={"catalog_numbers": ["1756-L61/B"]}).json()["parts"] == []


def test_safety_part_from_unknown_source_cannot_be_chosen(env):
    client, _, _, _, ids = env
    rfq = new_rfq(client, ids)
    l2 = rfq["lines"][1]["id"]
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/quotes", json={
        "rfq_line_id": l2, "supplier_id": ids["sup"]["second"], "catalog_number": "440R-S12R2", "condition": "surplus",
        "unit_price": "90", "currency": "USD", "lead_time_days": 2})
    qid = r.json()["id"]
    line = client.get(f"/sourcing/rfqs/{rfq['id']}").json()["lines"][1]
    flags = {f["code"]: f["severity"] for f in line["comparison"]["quotes"][0]["flags"]}
    assert flags["unknown_source_safety"] == "block" and flags["no_warranty"] == "block"
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/decisions", json={"rfq_line_id": l2, "quote_id": qid,
                                                                   "reason": "cheapest"})
    assert r.status_code == 422 and "Safety part" in r.json()["detail"]


def test_ai_not_configured_and_scopes(env):
    client, who, _, state, ids = env
    rfq = new_rfq(client, ids)
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/quotes/extract", json={"supplier_id": ids["sup"]["phoenix"],
                                                                         "text": REPLY})
    assert r.status_code == 201 and r.json()["ai_status"] == "not_configured" and r.json()["quotes"] == []
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/quotes/extract",
                    json={"supplier_id": "00000000-0000-0000-0000-000000000001", "text": REPLY})
    assert r.status_code == 422
    # the harness stands in for require(); the in-route check still needs plant:write next to ai:use
    who.current = principal(scopes=frozenset({"plant:read", "ai:use"}))
    assert client.post(f"/sourcing/rfqs/{rfq['id']}/quotes/extract",
                       json={"supplier_id": ids["sup"]["phoenix"], "text": REPLY}).status_code == 403
    assert client.get(f"/sourcing/rfqs/{rfq['id']}").status_code == 200


def test_route_scopes():
    """Reads need plant:read, changes plant:write, AI extraction ai:use (+ plant:write in the route)."""
    want = {("GET", "/sourcing/rfqs/{rfq_id}"): "plant:read", ("POST", "/sourcing/suppliers"): "plant:write",
            ("POST", "/sourcing/rfqs/{rfq_id}/decisions"): "plant:write",
            ("POST", "/sourcing/rfqs/{rfq_id}/quotes/extract"): "ai:use",
            ("POST", "/sourcing/on-order"): "plant:read"}
    got = {}
    for r in routes.router.routes:
        for dep in r.dependant.dependencies:
            if dep.name == "principal":
                scope = next((c.cell_contents for c in (dep.call.__closure__ or ())
                              if isinstance(c.cell_contents, str)), None)
                for m in r.methods:
                    got[(m, r.path)] = scope
    for k, v in want.items():
        assert got[k] == v, k
    assert all(v in {"plant:read", "plant:write", "ai:use"} for v in got.values())


def test_other_tenant_sees_nothing(env):
    client, who, _, _, ids = env
    rfq = new_rfq(client, ids)
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get(f"/sourcing/rfqs/{rfq['id']}").status_code == 404
    assert client.get("/sourcing/suppliers").json()["items"] == []
    assert client.get(f"/lines/{ids['line']}/sourcing").status_code == 404
    assert client.post(f"/sourcing/rfqs/{rfq['id']}/sent",
                       json={"supplier_id": ids["sup"]["northline"]}).status_code == 404


def test_cancel(env):
    client, _, _, _, ids = env
    rfq = new_rfq(client, ids)
    r = client.post(f"/sourcing/rfqs/{rfq['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert client.post(f"/sourcing/rfqs/{rfq['id']}/cancel").status_code == 409
