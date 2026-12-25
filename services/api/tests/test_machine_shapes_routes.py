"""Machine shape routes (brief 338) on in-memory stores. The repository runs on Postgres in
packages/store/tests/test_machine_shapes_db.py."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from store.errors import StoreNotFound

from api.routes import machine_models as routes

from v3_harness import TENANT_A, install_fake_store, make_client, principal

WHEN = datetime(2026, 12, 20, tzinfo=timezone.utc)


class FakeShapes:
    def __init__(self, machines):
        self.machines = machines          # {machine_id: (tenant, category)}
        self.rows = {}

    def _visible(self, s, machine_id):
        if self.machines.get(machine_id, (None,))[0] != s.tenant_id:
            raise StoreNotFound("Machine not found")

    def _one(self, machine_id):
        shape, name = self.rows.get(machine_id, (None, None))
        return SimpleNamespace(machine_id=machine_id, category=self.machines[machine_id][1], shape=shape,
                               set_by_name=name, set_at=WHEN if machine_id in self.rows else None)

    def list_line(self, s, machine_id):
        self._visible(s, machine_id)
        return [self._one(m) for m, (tenant, _) in self.machines.items() if tenant == s.tenant_id]

    def set_shape(self, s, machine_id, shape, *, fallback_name):
        self._visible(s, machine_id)
        self.rows[machine_id] = (shape, fallback_name)
        return self._one(machine_id)


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    mine, theirs = uuid.uuid4(), uuid.uuid4()
    repo = FakeShapes({mine: (TENANT_A, "conveyor"), theirs: ("someone-else", "other")})
    monkeypatch.setattr(routes, "_shapes", lambda: repo)
    client, who = make_client(routes.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    return client, who, mine, theirs


def test_the_line_lists_each_machines_type_and_choice(env):
    client, _, mine, _ = env
    r = client.get(f"/machines/{mine}/line-shapes")
    assert r.status_code == 200, r.text
    assert r.json() == {"items": [{"machine_id": str(mine), "category": "conveyor", "shape": None,
                                   "set_by_name": None, "set_at": None}]}


def test_a_choice_is_saved_with_who_and_when_and_can_be_given_back(env):
    client, _, mine, _ = env
    r = client.put(f"/machines/{mine}/shape", json={"shape": "palletizer"})
    assert r.status_code == 200, r.text
    assert r.json()["shape"] == "palletizer" and r.json()["set_at"] and r.json()["set_by_name"]
    assert client.put(f"/machines/{mine}/shape", json={"shape": None}).json()["shape"] is None
    assert client.put(f"/machines/{mine}/shape", json={"shape": "block"}).json()["shape"] == "block"


@pytest.mark.parametrize("body", [{"shape": "spaceship"}, {}])
def test_only_known_shapes(env, body):
    client, _, mine, _ = env
    assert client.put(f"/machines/{mine}/shape", json=body).status_code == 422


def test_another_companys_machine_is_not_found(env):
    client, _, _, theirs = env
    assert client.get(f"/machines/{theirs}/line-shapes").status_code == 404
    assert client.put(f"/machines/{theirs}/shape", json={"shape": "tank"}).status_code == 404
