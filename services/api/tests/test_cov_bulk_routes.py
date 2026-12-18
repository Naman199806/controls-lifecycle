"""Coverage for api.routes.bulk (brief 267) on a real Postgres: machine criticality in bulk (preview, apply, undo, undo
twice), paste into machines, copy-line errors and permission, and other tenants. 403 for read-only keys and keys with
no person behind them, 404 for unknown lines and batches, 409 for undoing twice, 422 for bad input."""
from __future__ import annotations

import uuid

import cov_pg
import pytest

from api.core.auth import Principal
from api.core.permissions import get_permission_resolver
from api.routes import bulk as routes


class Deny:
    def __init__(self, *actions):
        self.actions = set(actions)

    def allowed(self, principal, action):
        return action not in self.actions


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_bulk")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def world(engine, tenants):
    from store import machines, tenant_session

    a = tenants[0]
    plant, l1 = cov_pg.plant_line(engine, a, "Bulk plant", "Line 1")
    _, l2 = cov_pg.plant_line(engine, a, "Bulk plant 2", "Line 2")
    _, lb = cov_pg.plant_line(engine, tenants[1], "Other bulk plant", "Other line")
    with tenant_session(engine, a.tid, a.owner) as s:
        mine = [str(machines.create(s, l1, n, criticality=2).id) for n in ("Filler", "Capper", "Labeler")]
    with tenant_session(engine, tenants[1].tid, tenants[1].owner) as s:
        theirs = str(machines.create(s, lb, "Their filler", criticality=2).id)
    return {"plant": plant, "l1": l1, "l2": l2, "lb": lb, "mine": mine, "theirs": theirs}


@pytest.fixture
def api(engine, tenants, world, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    c.app.dependency_overrides[get_permission_resolver] = lambda: Deny()
    cov_pg.act(who, tenants[0])
    return c, who


def test_machines_preview_apply_and_undo(api, world):
    c, _ = api
    url = f"/lines/{world['l1']}/bulk/machines"
    ids = world["mine"][:2]
    pre = c.post(url, json={"ids": ids, "criticality": 5, "preview": True})
    assert pre.status_code == 200, pre.text
    assert pre.json()["preview"] is True and pre.json()["summary"]["will_change"] == 2 and pre.json()["batch_id"] is None
    done = c.post(url, json={"ids": ids, "criticality": 5, "preview": False})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["changed"] == 2 and body["batch_id"] and len(body["rows"]) == 2
    again = c.post(url, json={"ids": ids, "criticality": 5, "preview": False}).json()
    assert again["changed"] == 0 and again["summary"]["already"] == 2
    undone = c.post(f"/bulk/{body['batch_id']}/undo")
    assert undone.status_code == 200 and undone.json()["changed"] == 2
    assert c.post(f"/bulk/{body['batch_id']}/undo").status_code == 409
    assert c.post(f"/bulk/{uuid.uuid4()}/undo").status_code == 404


def test_rows_of_another_company_are_left_out_and_cannot_be_undone(api, world, tenants):
    c, who = api
    url = f"/lines/{world['l1']}/bulk/machines"
    r = c.post(url, json={"ids": [world["mine"][2], world["theirs"], str(uuid.uuid4())], "criticality": 4, "preview": False})
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == 1 and len(r.json()["skipped"]) == 2
    batch = r.json()["batch_id"]
    cov_pg.act(who, tenants[1])
    assert c.post(f"/bulk/{batch}/undo").status_code == 404
    # the other tenant cannot change this company's machine through its own line either
    lb = world["lb"]
    mixed = c.post(f"/lines/{lb}/bulk/machines", json={"ids": [world["mine"][0]], "criticality": 1, "preview": False})
    assert mixed.status_code == 200 and mixed.json()["changed"] == 0
    assert c.get(f"/lines/{world['l1']}/pm/owners").status_code == 404


def test_scope_and_person_checks(api, world, tenants):
    c, who = api
    url = f"/lines/{world['l1']}/bulk/machines"
    body = {"ids": [world["mine"][0]], "criticality": 3}
    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.post(url, json=body).status_code == 403
    assert c.post(f"/bulk/{uuid.uuid4()}/undo").status_code == 403
    assert c.get(f"/lines/{world['l1']}/pm/owners").status_code == 200
    who.current = Principal(kind="service", user_id=None, tenant_id=tenants[0].tid, scopes=cov_pg.SCOPES)
    refused = c.post(url, json=body)
    assert refused.status_code == 403 and "signed-in" in refused.json()["detail"]
    assert c.post("/bulk/paste", json={"target": "machines", "scope_id": world["l1"], "text": "Name\nX"}).status_code in (403, 422)


def test_paste_into_machines_preview_then_write(api, world):
    c, _ = api
    text = "Name\tCriticality\nPress 1\t4\nPress 2\t3\n\t5"
    pre = c.post("/bulk/paste", json={"target": "machines", "scope_id": world["l2"], "text": text, "preview": True})
    assert pre.status_code == 200, pre.text
    assert pre.json()["written"] == 0 and pre.json()["would_add"] == 2 and len(pre.json()["rejected"]) == 1
    assert pre.json()["rejected"][0]["message"] == "The machine has no name."
    wrote = c.post("/bulk/paste", json={"target": "machines", "scope_id": world["l2"], "text": text, "preview": False})
    assert wrote.status_code == 200 and wrote.json()["written"] == 2
    dup = c.post("/bulk/paste", json={"target": "machines", "scope_id": world["l2"], "text": "Name\nPress 1", "preview": False})
    assert dup.status_code == 200 and dup.json()["written"] == 0
    assert "already on this line" in dup.json()["rejected"][0]["message"]
    unknown = c.post("/bulk/paste", json={"target": "machines", "scope_id": str(uuid.uuid4()), "text": text})
    assert unknown.status_code in (404, 422)


def test_copy_line_errors(api, world):
    c, _ = api
    kinds = ("round_checklist", "stop_reasons")
    for kind in kinds:
        same = c.post("/bulk/copy-line", json={"kind": kind, "from_line_id": world["l1"], "to_line_id": world["l1"], "preview": True})
        assert same.status_code == 422, kind
        ghost = c.post("/bulk/copy-line", json={"kind": kind, "from_line_id": world["l1"], "to_line_id": str(uuid.uuid4()), "preview": True})
        assert ghost.status_code == 404, kind
    nothing = c.post("/bulk/copy-line", json={"kind": "round_checklist", "from_line_id": world["l1"], "to_line_id": world["l2"], "preview": True})
    assert nothing.status_code == 422 and "round" in nothing.json()["detail"]
    other = c.post("/bulk/copy-line", json={"kind": "stop_reasons", "from_line_id": world["l1"], "to_line_id": world["lb"], "preview": True})
    assert other.status_code in (404, 422)
