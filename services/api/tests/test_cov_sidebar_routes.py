"""Coverage for api.routes.sidebar with an in-memory stand-in for store.sidebar_prefs (tenant-keyed)."""
from __future__ import annotations

from uuid import uuid4

import pytest
from store import sidebar_prefs as sp
from store.errors import StoreNotFound
from fastapi import HTTPException

from api.routes import sidebar as routes
from cov267_api import install_session, make_client
from v3_harness import TENANT_B, USER_B, principal

PLANT = uuid4()


class FakePrefs:
    def __init__(self):
        self.prefs = {}
        self.plants = {}

    def get_prefs(self, s):
        return self.prefs.get(s.tenant_id)

    def save_prefs(self, s, pins, groups):
        doc = sp.check_prefs(pins, groups)
        self.prefs[s.tenant_id] = doc
        return doc

    def reset_prefs(self, s):
        self.prefs.pop(s.tenant_id, None)

    def my_plant(self, s):
        return PLANT

    def get_plant(self, s, plant_id):
        got = self.plants.get((s.tenant_id, str(plant_id)))
        if got is None and plant_id != PLANT:
            raise StoreNotFound("plant not found")
        return got or sp.PlantSidebar(plant_id=plant_id)

    def set_plant(self, s, plant_id, defaults, locked):
        if s.user_id == USER_B:
            raise HTTPException(403, "owner or admin only")
        d, l = sp.check_plant(defaults, locked)
        self.plants[(s.tenant_id, str(plant_id))] = sp.PlantSidebar(plant_id=plant_id, defaults=d, locked=l)
        return self.plants[(s.tenant_id, str(plant_id))]


@pytest.fixture
def env(monkeypatch):
    fake = FakePrefs()
    for name in ("get_prefs", "save_prefs", "reset_prefs", "my_plant", "get_plant", "set_plant"):
        monkeypatch.setattr(routes.sidebar, name, getattr(fake, name))

    install_session(monkeypatch)
    c, who = make_client(routes.router)
    return c, who


def test_my_sidebar_empty_then_saved_then_reset(env):
    c, _ = env
    b = c.get("/me/sidebar").json()
    assert b["prefs"] is None and b["plant_id"] == str(PLANT)
    r = c.put("/me/sidebar", json={"pins": [{"key": "home"}, {"key": "tickets", "label": "Mine"}], "groups": []})
    assert r.status_code == 200 and r.json()["pins"][1]["label"] == "Mine"
    assert c.get("/me/sidebar").json()["prefs"]["pins"][0]["key"] == "home"
    assert c.delete("/me/sidebar").status_code == 204
    assert c.get("/me/sidebar").json()["prefs"] is None


def test_prefs_are_per_tenant(env):
    c, who = env
    c.put("/me/sidebar", json={"pins": [{"key": "home"}], "groups": []})
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get("/me/sidebar").json()["prefs"] is None


def test_422_on_bad_body_and_store_rules(env):
    c, _ = env
    assert c.put("/me/sidebar", json={"pins": "x"}).status_code == 422
    assert c.put("/me/sidebar", json={"pins": [{"key": "tickets"}], "groups": []}).status_code == 422  # Home must be first
    assert c.put("/me/sidebar", json={"pins": [{"key": "home", "label": "x" * 99}], "groups": []}).status_code == 422


def test_plant_defaults_set_and_read(env):
    c, _ = env
    r = c.put(f"/plants/{PLANT}/sidebar", json={"defaults": {"manager": ["home", "tickets"]}, "locked": ["tickets"]})
    assert r.status_code == 200 and r.json()["locked"] == ["tickets"]
    assert c.get(f"/plants/{PLANT}/sidebar").json()["defaults"]["manager"] == ["home", "tickets"]


def test_plant_write_rules(env):
    c, who = env
    body = {"defaults": {}, "locked": ["a", "b", "c", "d"]}
    assert c.put(f"/plants/{PLANT}/sidebar", json=body).status_code == 422          # at most 3 locks (schema)
    assert c.put(f"/plants/{PLANT}/sidebar", json={"defaults": {"admin": ["home"]}, "locked": []}).status_code == 422
    assert c.get(f"/plants/{uuid4()}/sidebar").status_code == 404
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.put(f"/plants/{PLANT}/sidebar", json={"defaults": {}, "locked": []}).status_code == 403   # not owner/admin


def test_scopes(env):
    c, who = env
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get("/me/sidebar").status_code == 403
    assert c.put("/me/sidebar", json={"pins": [], "groups": []}).status_code == 403
    assert c.delete("/me/sidebar").status_code == 403
    assert c.get(f"/plants/{PLANT}/sidebar").status_code == 403
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.put(f"/plants/{PLANT}/sidebar", json={"defaults": {}, "locked": []}).status_code == 403
