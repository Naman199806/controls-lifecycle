"""LOTO routes (brief 101). The hands-on rule runs without a database; the rest on a real Postgres with RLS."""
from __future__ import annotations

import uuid

import pytest

from api.routes import loto

TEMPLATE = {"energy_sources": [
    {"kind": "electrical", "label": "Main disconnect", "isolation_point": "Q1, panel +A1", "method": "Lock, try start"},
    {"kind": "pneumatic", "label": "Air", "isolation_point": "V1 dump valve", "method": "Close, bleed to 0 bar"}],
    "note": "Both before hands-on work"}


# ---- the rule, no database --------------------------------------------------------------------------

@pytest.mark.parametrize("text,hit", [
    ("Replaced the photo-eye PE-12", True),
    ("Cleared the jam at the infeed star wheel", True),
    ("Opened the guard door to reset the gripper", True),
    ("Adjusted the cam timing", True),
    ("Tightened the belt", True),
    ("Fault reset from the HMI, running again", False),
    ("Checked the alarm history", False),
    ("Operator says it stopped at 06:10", False),
])
def test_hands_on_keywords(text, hit):
    assert bool(loto.hands_on_steps([("event:action", "action", text)])) is hit


def test_part_used_is_always_hands_on():
    got = loto.hands_on_steps([("event:part_used", "part_used", "42EF-D2MPAK-F4 x1")])
    assert got[0].matched == "part_used"


def test_rule_cites_its_source():
    assert "1910.147" in loto.RULE_SOURCE and loto.RULE_ID


def test_no_route_controls_equipment():
    """Every LOTO route reads or records; none talks to a machine. Records say so explicitly."""
    assert loto.LotoRecordOut.model_fields["controls_equipment"].default is False
    for r in loto.router.routes:
        names = [d.call.__qualname__ for d in r.dependant.dependencies]
        assert any("require" in n or "dependency" in n for n in names), r.path


# ---- on a real database -----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def engine():
    from compliance_harness import migrated_engine

    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    from compliance_harness import make_tenants

    return make_tenants(engine, ("LOTO A", "LOTO B"))


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(loto.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1],
                            scopes=frozenset({"plant:read", "plant:write"}))
    return c, who


def test_template_lock_verify_release_by_line(client, engine, tenants):
    from compliance_harness import line_machine

    c, _ = client
    line_id, machine_id = line_machine(engine, tenants[0])
    t = c.get(f"/machines/{machine_id}/loto/template").json()
    assert t["exists"] is False and t["energy_sources"] == []
    no_tpl = c.post(f"/machines/{machine_id}/loto", json={"reason": "Die change", "locks": [{"person": "A", "lock_no": "7"}]})
    assert no_tpl.status_code == 422 and no_tpl.json()["error"]["code"] == "STORE_INVALID_INPUT"
    put = c.put(f"/machines/{machine_id}/loto/template", json=TEMPLATE)
    assert put.status_code == 200 and put.json()["exists"] is True and len(put.json()["energy_sources"]) == 2
    r = c.post(f"/machines/{machine_id}/loto", json={"reason": "Die change", "locks": [{"person": "A. Tech", "lock_no": "L-07"}]})
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["status"] == "locked" and rec["line_id"] == str(line_id) and rec["controls_equipment"] is False
    assert [e["label"] for e in rec["energy_sources"]] == ["Main disconnect", "Air"]
    assert c.post(f"/loto/{rec['id']}/verify", json={"note": ""}).status_code == 422
    v = c.post(f"/loto/{rec['id']}/verify", json={"note": "Try-start: no motion; 0 bar"})
    assert v.status_code == 200 and v.json()["status"] == "verified"
    assert c.post(f"/loto/{rec['id']}/verify", json={"note": "again"}).status_code == 409
    assert [x["id"] for x in c.get(f"/lines/{line_id}/loto", params={"status": "verified"}).json()["items"]] == [rec["id"]]
    rel = c.post(f"/loto/{rec['id']}/release", json={"note": "Guards on, area clear"})
    assert rel.status_code == 200 and rel.json()["status"] == "released"
    assert c.post(f"/loto/{rec['id']}/release", json={"note": "x"}).status_code == 409
    assert c.get(f"/loto/{rec['id']}").json()["release_note"] == "Guards on, area clear"
    assert c.get(f"/machines/{machine_id}/loto").json()["items"][0]["id"] == rec["id"]
    bad = c.put(f"/machines/{machine_id}/loto/template", json={"energy_sources": [{"kind": "magic", "label": "x",
                                                                                     "isolation_point": "y"}]})
    assert bad.status_code == 422


def test_incident_with_hands_on_steps_prompts_a_lockout(client, engine, tenants):
    from compliance_harness import line_machine
    from store import incidents, tenant_session

    c, _ = client
    _, machine_id = line_machine(engine, tenants[0], "Filler 3")
    with tenant_session(engine, *tenants[0]) as s:
        inc = incidents.create(s, incidents.IncidentIn(title="Infeed jam", machine_id=machine_id))
        incidents.add_event(s, inc.id, incidents.EventIn(kind="note", text="Stopped at 06:10"))
    calm = c.get(f"/incidents/{inc.id}/loto").json()
    assert calm["prompt"]["needed"] is False and calm["prompt"]["hands_on"] == []
    with tenant_session(engine, *tenants[0]) as s:
        incidents.add_event(s, inc.id, incidents.EventIn(kind="action", text="Cleared the jam at the star wheel"))
    got = c.get(f"/incidents/{inc.id}/loto").json()
    assert got["prompt"]["needed"] is True and got["prompt"]["rule"] == loto.RULE_ID
    assert got["prompt"]["hands_on"][0]["matched"].startswith("cleared")
    r = c.post(f"/machines/{machine_id}/loto", json={
        "reason": "Clear jam", "incident_id": str(inc.id), "locks": [{"person": "B", "lock_no": "3"}],
        "energy_sources": TEMPLATE["energy_sources"][:1]})
    assert r.status_code == 201
    done = c.get(f"/incidents/{inc.id}/loto").json()
    assert done["prompt"]["needed"] is False and done["prompt"]["open_records"] == 1
    assert [x["id"] for x in done["records"]] == [r.json()["id"]]


def test_other_tenant_sees_nothing(client, engine, tenants):
    from compliance_harness import line_machine
    from v3_harness import principal

    c, who = client
    line_id, machine_id = line_machine(engine, tenants[0])
    c.put(f"/machines/{machine_id}/loto/template", json=TEMPLATE)
    rec = c.post(f"/machines/{machine_id}/loto", json={"reason": "x", "locks": [{"person": "C", "lock_no": "1"}]}).json()
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=frozenset({"plant:read", "plant:write"}))
    assert c.get(f"/loto/{rec['id']}").status_code == 404
    assert c.get(f"/lines/{line_id}/loto").status_code == 404
    assert c.post(f"/loto/{rec['id']}/release", json={"note": "x"}).status_code == 404
    assert c.get(f"/machines/{machine_id}/loto/template").status_code == 404
    assert c.post(f"/machines/{machine_id}/loto", json={"reason": "x", "locks": [{"person": "C", "lock_no": "1"}],
                                                       "energy_sources": TEMPLATE["energy_sources"]}).status_code == 404
    assert uuid.UUID(rec["id"])
