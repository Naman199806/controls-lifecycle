"""Coverage for api.routes.loto (brief 267). No Postgres: a tenant-scoped LOTO store fake that follows the real
transitions (locked -> verified -> released) and raises the real store errors."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace as N

import pytest
import store
from store import audit
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.pagination import Page

from api.routes import loto as routes
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
WRITE = frozenset({"plant:read", "plant:write"})
SRC = {"kind": "electrical", "label": "Main disconnect", "isolation_point": "Panel A", "method": "Lock and tag"}
LOCK = {"person": "Ana", "lock_no": "L-1"}


class FakeAudit:
    EnergySourceIn, LockIn, EnergySource = audit.EnergySourceIn, audit.LockIn, audit.EnergySource

    def __init__(self, db):
        self.db, self.templates, self.records = db, {}, {}

    def _own(self, s, table):
        return {k: v for k, (t, v) in table.items() if t == s.tenant_id}

    def get_template(self, s, mid):
        return self._own(s, self.templates).get(str(mid))

    def put_template(self, s, mid, sources, note=None):
        self.db.get(s, "machine", mid)
        t = audit.LotoTemplate(id=uuid.uuid4(), machine_id=mid, energy_sources=tuple(
            audit.EnergySource(x.kind, x.label, x.isolation_point, x.method) for x in sources), note=note,
            updated_by=uuid.UUID(s.user_id), updated_at=NOW)
        self.templates[str(mid)] = (s.tenant_id, t)
        return t

    def lock(self, s, mid, reason, *, locks, energy_sources=None, incident_id=None):
        m = self.db.get(s, "machine", mid)
        if energy_sources is None:
            tpl = self.get_template(s, mid)
            if tpl is None:
                raise StoreInvalidInput("this machine has no LOTO template: list its energy sources first")
            sources = tpl.energy_sources
        else:
            sources = tuple(audit.EnergySource(x.kind, x.label, x.isolation_point, x.method) for x in energy_sources)
        r = audit.LotoRecord(
            id=uuid.uuid4(), machine_id=mid, line_id=uuid.UUID(str(m.line_id)) if m.line_id else None,
            incident_id=incident_id, reason=reason, energy_sources=sources, locks=tuple(locks), status="locked",
            locked_by=uuid.UUID(s.user_id), locked_at=NOW, verified_by=None, verified_at=None,
            verification_note=None, released_by=None, released_at=None, release_note=None)
        self.records[r.id] = (s.tenant_id, r)
        return r

    def get_record(self, s, rid):
        got = self._own(s, self.records).get(rid)
        if got is None:
            raise StoreNotFound(f"loto_record {rid} not found")
        return got

    def _set(self, s, r, **kw):
        from dataclasses import replace
        r = replace(r, **kw)
        self.records[r.id] = (s.tenant_id, r)
        return r

    def verify(self, s, rid, note):
        cur = self.get_record(s, rid)
        if not note.strip():
            raise StoreInvalidInput("say what was checked to prove zero energy")
        if cur.status != "locked":
            raise StoreInvalidTransition(f"cannot verify a {cur.status} LOTO record")
        return self._set(s, cur, status="verified", verified_by=uuid.UUID(s.user_id), verified_at=NOW,
                         verification_note=note)

    def release(self, s, rid, note=""):
        cur = self.get_record(s, rid)
        if cur.status == "released":
            raise StoreInvalidTransition("LOTO record already released")
        if cur.status == "locked" and not note.strip():
            raise StoreInvalidInput("releasing without verification needs a note saying why")
        return self._set(s, cur, status="released", released_by=uuid.UUID(s.user_id), released_at=NOW,
                         release_note=note.strip() or None)

    def list_records(self, s, *, line_id=None, machine_id=None, incident_id=None, status=None, cursor=None, limit=None):
        out = [r for r in self._own(s, self.records).values()
               if (line_id is None or r.line_id == line_id) and (machine_id is None or r.machine_id == machine_id)
               and (incident_id is None or r.incident_id == incident_id) and (status is None or r.status == status)]
        return Page(items=out, next_cursor=None)


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    fa = FakeAudit(db)
    for name in ("get_template", "put_template", "lock", "get_record", "verify", "release", "list_records"):
        monkeypatch.setattr(audit, name, getattr(fa, name))
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    s = N(tenant_id=who.current.tenant_id, user_id=who.current.user_id)
    plant = store.plants.create(s, "P")
    line = store.lines.create(s, plant.id, "L1")
    machine = store.machines.create(s, line.id, "Press")
    return c, who, fa, machine, line


def _lock(c, mid, **kw):
    r = c.post(f"/machines/{mid}/loto", json={"reason": "Replace belt", "locks": [LOCK], "energy_sources": [SRC], **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_template_missing_then_saved(env):
    c, _, _, m, _ = env
    assert c.get(f"/machines/{m.id}/loto/template").json() == {
        "machine_id": str(m.id), "exists": False, "energy_sources": [], "note": None, "updated_by": None,
        "updated_at": None}
    r = c.put(f"/machines/{m.id}/loto/template", json={"energy_sources": [SRC], "note": "Check air"})
    assert r.status_code == 200 and r.json()["exists"] and r.json()["note"] == "Check air"
    got = c.get(f"/machines/{m.id}/loto/template").json()
    assert got["energy_sources"][0]["label"] == "Main disconnect"


def test_template_validation_and_unknown_machine(env):
    c, _, _, m, _ = env
    assert c.put(f"/machines/{m.id}/loto/template", json={"energy_sources": []}).status_code == 422
    assert c.put(f"/machines/{m.id}/loto/template", json={"energy_sources": [{**SRC, "kind": "magic"}]}).status_code == 422
    assert c.put(f"/machines/{m.id}/loto/template", json={"energy_sources": [{**SRC, "label": ""}]}).status_code == 422
    assert c.put(f"/machines/{m.id}/loto/template", json={"energy_sources": [SRC], "note": "x" * 2001}).status_code == 422
    ghost = uuid.uuid4()
    assert c.get(f"/machines/{ghost}/loto/template").status_code == 404
    assert c.put(f"/machines/{ghost}/loto/template", json={"energy_sources": [SRC]}).status_code == 404
    assert c.post(f"/machines/{ghost}/loto", json={"reason": "r", "locks": [LOCK], "energy_sources": [SRC]}).status_code == 404


def test_lock_uses_the_template_unless_sources_are_given(env):
    c, _, _, m, _ = env
    body = {"reason": "Clear jam", "locks": [LOCK]}
    no_template = c.post(f"/machines/{m.id}/loto", json=body)
    assert no_template.status_code == 422 and "template" in no_template.text
    c.put(f"/machines/{m.id}/loto/template", json={"energy_sources": [SRC]})
    rec = c.post(f"/machines/{m.id}/loto", json=body).json()
    assert rec["status"] == "locked" and rec["energy_sources"][0]["isolation_point"] == "Panel A"
    assert rec["controls_equipment"] is False and rec["locks"] == [LOCK]


@pytest.mark.parametrize("bad", [{"reason": ""}, {"reason": "x" * 501}, {"locks": []}, {"locks": [{"person": "", "lock_no": "1"}]},
                                 {"locks": [LOCK] * 51}, {"incident_id": "nope"}])
def test_lock_validation(env, bad):
    c, _, _, m, _ = env
    body = {"reason": "r", "locks": [LOCK], "energy_sources": [SRC], **bad}
    assert c.post(f"/machines/{m.id}/loto", json=body).status_code == 422


def test_lifecycle_verify_then_release_and_the_errors_on_the_way(env):
    c, _, _, m, _ = env
    rid = _lock(c, m.id)["id"]
    assert c.post(f"/loto/{rid}/verify", json={"note": ""}).status_code == 422
    assert c.post(f"/loto/{rid}/release", json={}).status_code == 422             # never verified: say why
    v = c.post(f"/loto/{rid}/verify", json={"note": "Try-start: no motion"}).json()
    assert v["status"] == "verified" and v["verification_note"] == "Try-start: no motion"
    again = c.post(f"/loto/{rid}/verify", json={"note": "again"})
    assert again.status_code == 409
    rel = c.post(f"/loto/{rid}/release", json={}).json()
    assert rel["status"] == "released" and rel["release_note"] is None
    assert c.post(f"/loto/{rid}/release", json={"note": "x"}).status_code == 409
    assert c.get(f"/loto/{rid}").json()["status"] == "released"
    assert c.post(f"/loto/{rid}/release", json={"note": "x" * 1001}).status_code == 422


def test_unknown_record_is_404(env):
    c, _, _, _, _ = env
    ghost = uuid.uuid4()
    assert c.get(f"/loto/{ghost}").status_code == 404
    assert c.post(f"/loto/{ghost}/verify", json={"note": "x"}).status_code == 404
    assert c.post(f"/loto/{ghost}/release", json={"note": "x"}).status_code == 404


def test_machine_and_line_lists_filter_and_page(env):
    c, _, _, m, line = env
    a, b = _lock(c, m.id)["id"], _lock(c, m.id)["id"]
    c.post(f"/loto/{b}/verify", json={"note": "ok"})
    assert len(c.get(f"/machines/{m.id}/loto").json()["items"]) == 2
    assert [r["id"] for r in c.get(f"/machines/{m.id}/loto", params={"status": "verified"}).json()["items"]] == [b]
    assert len(c.get(f"/lines/{line.id}/loto").json()["items"]) == 2
    assert len(c.get(f"/lines/{line.id}/loto", params={"machine_id": str(m.id), "status": "locked"}).json()["items"]) == 1
    assert c.get(f"/machines/{m.id}/loto", params={"status": "weird"}).status_code == 422
    assert c.get(f"/machines/{m.id}/loto", params={"limit": 0}).status_code == 422
    assert c.get(f"/machines/{m.id}/loto", params={"limit": 501}).status_code == 422
    assert c.get(f"/machines/{uuid.uuid4()}/loto").status_code == 404
    assert c.get(f"/lines/{uuid.uuid4()}/loto").status_code == 404
    assert a != b


def test_tenant_b_sees_nothing_of_tenant_a(env):
    c, who, _, m, line = env
    rid = _lock(c, m.id)["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.get(f"/loto/{rid}").status_code == 404
    assert c.post(f"/loto/{rid}/verify", json={"note": "x"}).status_code == 404
    assert c.get(f"/machines/{m.id}/loto").status_code == 404
    assert c.get(f"/lines/{line.id}/loto").status_code == 404
    assert c.get(f"/machines/{m.id}/loto/template").status_code == 404


# ---- incident prompt --------------------------------------------------------------------------------

def _incident(monkeypatch, machine_id, events=(), actions=()):
    inc = N(id=uuid.uuid4(), machine_id=machine_id)

    def get(s, iid):
        if iid != inc.id:
            raise StoreNotFound("incident not found")
        return inc

    monkeypatch.setattr(store.incidents, "get", get)
    monkeypatch.setattr(store.incidents, "list_events", lambda s, iid: list(events))
    monkeypatch.setattr(store.incidents, "list_actions", lambda s, iid: list(actions))
    return inc


def test_incident_needing_loto_names_the_hands_on_steps(env, monkeypatch):
    c, _, _, m, _ = env
    old, new = uuid.uuid4(), uuid.uuid4()
    events = [N(id=old, kind="note", text="Replaced the belt", superseded_by=new),
              N(id=new, kind="note", text="Cleared the jam by hand", superseded_by=None),
              N(id=uuid.uuid4(), kind="part_used", text="22-FAN1", superseded_by=None),
              N(id=uuid.uuid4(), kind="note", text="Operator noticed noise", superseded_by=None)]
    actions = [N(kind="repair", title="Tighten the guard bolts", status="open"),
               N(kind="repair", title="Weld bracket", status="cancelled")]
    inc = _incident(monkeypatch, m.id, events, actions)
    b = c.get(f"/incidents/{inc.id}/loto").json()
    assert b["prompt"]["needed"] is True and b["prompt"]["rule"] == "loto.hands_on.v1" and "1910.147" in b["prompt"]["source"]
    assert [x["source"] for x in b["prompt"]["hands_on"]] == ["event:note", "event:part_used", "action:repair"]
    assert b["prompt"]["hands_on"][0]["matched"] == "cleared the jam" or "jam" in b["prompt"]["hands_on"][0]["matched"]
    assert b["machine_id"] == str(m.id) and b["records"] == []
    # a record exists: the prompt stops asking and counts it as open
    _lock(c, m.id, incident_id=str(inc.id))
    again = c.get(f"/incidents/{inc.id}/loto").json()
    assert again["prompt"]["needed"] is False and again["prompt"]["open_records"] == 1 and len(again["records"]) == 1


def test_incident_without_hands_on_work_needs_no_loto(env, monkeypatch):
    c, _, _, m, _ = env
    inc = _incident(monkeypatch, m.id, [N(id=uuid.uuid4(), kind="note", text="Operator saw a flicker", superseded_by=None)])
    assert c.get(f"/incidents/{inc.id}/loto").json()["prompt"] == {
        "needed": False, "hands_on": [], "open_records": 0, "rule": routes.RULE_ID, "source": routes.RULE_SOURCE}
    assert c.get(f"/incidents/{uuid.uuid4()}/loto").status_code == 404


def test_hands_on_rule_is_pure_and_truncates():
    got = routes.hands_on_steps([("event:note", "note", "x" * 400 + " replace the fuse"), ("event:note", "note", None)])
    assert len(got) == 1 and len(got[0].text) == 300 and got[0].matched == "replace"     # the match is found past the cut
    got = routes.hands_on_steps([("action:repair", "repair", "Lubricate the chain")])
    assert got[0].matched == "lubricate" and got[0].source == "action:repair"
