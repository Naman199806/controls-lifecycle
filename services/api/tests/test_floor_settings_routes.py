"""Brief 319: GET/PUT /me/floor-settings, with an in-memory stand-in for store.floor_settings.
The real table and its row-level security are covered in tests/e2e/test_floor_settings.py."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from store import floor_settings as store_settings
from test_permissions_routes import auth, make_app

from api.routes import floor_settings as routes

USER, OTHER, TENANT = (str(uuid.uuid4()) for _ in range(3))


@pytest.fixture()
def client(monkeypatch):
    rows: dict[str, dict] = {}

    @contextmanager
    def db(principal):
        yield SimpleNamespace(user_id=principal.user_id)

    def get(s):
        return store_settings.FloorSettings(**rows.get(s.user_id, {}))

    def save(s, changes):
        rows.setdefault(s.user_id, {}).update(store_settings.check_changes(changes))
        return get(s)

    monkeypatch.setattr(routes, "tenant_db", db)
    monkeypatch.setattr(routes.settings, "get", get)
    monkeypatch.setattr(routes.settings, "save", save)
    c = TestClient(make_app(routes.router), raise_server_exceptions=False)
    c.h = {u: auth(u, TENANT) for u in (USER, OTHER)}
    return c


def test_nothing_saved_reads_as_nulls_and_the_company_default(client):
    assert client.get("/me/floor-settings", headers=client.h[USER]).json() == {
        "locale": None, "glove": None, "glare": None, "default_locale": "en"}


def test_saving_one_setting_keeps_the_others_and_is_per_person(client):
    put = lambda body: client.put("/me/floor-settings", json=body, headers=client.h[USER])  # noqa: E731
    assert put({"locale": "es"}).json()["locale"] == "es"
    assert put({"glove": True}).json() == {"locale": "es", "glove": True, "glare": None, "default_locale": "en"}
    assert put({"glare": False, "locale": None}).json()["locale"] == "es"      # null means "leave it"
    assert client.get("/me/floor-settings", headers=client.h[OTHER]).json()["locale"] is None


@pytest.mark.parametrize("body", [{"locale": "fr"}, {"glove": "sometimes"}, {"size": "xlarge"}, {}])
def test_bad_or_empty_changes_are_refused(client, body):
    assert client.put("/me/floor-settings", json=body, headers=client.h[USER]).status_code in (400, 422)


def test_signed_out_is_refused(client):
    assert client.get("/me/floor-settings").status_code == 401
