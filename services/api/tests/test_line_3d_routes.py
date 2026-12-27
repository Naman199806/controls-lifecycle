"""Saved views and part places (brief 342). No Postgres: the store is faked; tests/e2e covers the real rows."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace as N

import pytest
from store import line_3d as repo
from store.errors import StoreNotFound

from api.routes import line_3d
from cov267_api_helpers import READ, WRITE, client_for, install_session

LINE, MACHINE = uuid.uuid4(), uuid.uuid4()
AT = datetime(2026, 12, 27, tzinfo=timezone.utc)
VIEW = {"name": "Filler end", "view": "orbit", "position": [1, 5, 9], "target": [1, 0, 2]}


@pytest.fixture
def fake(monkeypatch):
    install_session(monkeypatch)
    views: dict = {}
    places: dict = {}

    def add_view(s, line, *, user_id, scope, name, view, position, target, by):
        v = N(id=uuid.uuid4(), name=name, scope=scope, view=view, position=position, target=target,
              user_id=user_id, created_by_name=by)
        views[v.id] = v
        return v

    def remove_view(s, line, view_id, *, scope, user_id):
        v = views.get(view_id)
        if v is None or v.scope != scope or (scope == "mine" and v.user_id != user_id):
            raise StoreNotFound("view not found")
        del views[view_id]

    def place(s, machine, *, catalog_number, x, y, z, user_id, name):
        places[catalog_number] = N(catalog_number=catalog_number, x=x, y=y, z=z, placed_by_name=name, placed_at=AT)

    monkeypatch.setattr(repo, "views", lambda s, line, user: [v for v in views.values() if v.scope == "line" or v.user_id == user])
    monkeypatch.setattr(repo, "add_view", add_view)
    monkeypatch.setattr(repo, "remove_view", remove_view)
    monkeypatch.setattr(repo, "places", lambda s, m: list(places.values()))
    monkeypatch.setattr(repo, "place", place)
    monkeypatch.setattr(repo, "remove_place", lambda s, m, c: places.pop(c, None))
    role = {"is": "technician"}
    monkeypatch.setattr(line_3d, "_role", lambda s, principal, machine: role["is"])
    return N(views=views, places=places, role=role)


def test_my_views_and_the_lines_named_ones(fake):
    c, who = client_for(line_3d.router)
    mine = c.post(f"/lines/{LINE}/views", json=VIEW)
    assert mine.status_code == 200, mine.text
    named = c.post(f"/lines/{LINE}/named-views", json={**VIEW, "name": "Whole line", "your_name": "Sample lead"}).json()
    got = c.get(f"/lines/{LINE}/views").json()["views"]
    assert [(v["name"], v["scope"], v["mine"]) for v in got] == [("Filler end", "mine", True), ("Whole line", "line", False)]
    assert got[1]["by"] == "Sample lead"
    # A named view is not removed as one of my own.
    assert c.delete(f"/lines/{LINE}/views/{named['id']}").status_code == 404
    assert c.delete(f"/lines/{LINE}/named-views/{named['id']}").status_code == 204
    assert c.delete(f"/lines/{LINE}/views/{mine.json()['id']}").status_code == 204
    assert not fake.views


def test_a_view_is_checked(fake):
    c, _ = client_for(line_3d.router)
    for bad in ({**VIEW, "name": "  "}, {**VIEW, "view": "fly"}, {**VIEW, "position": [1, 2]}, {**VIEW, "extra": 1},
                {**VIEW, "target": [1e9, 0, 0]}):
        assert c.post(f"/lines/{LINE}/views", json=bad).status_code == 422, bad


def test_a_part_is_placed_with_who_and_when_and_removed(fake):
    c, _ = client_for(line_3d.router)
    url = f"/machines/{MACHINE}/part-places"
    assert c.get(url).json() == {"places": [], "can_place": True}
    got = c.put(url, json={"catalog_number": " 1756-l83e/b ", "x": 0.5, "y": 0.25, "z": 0, "your_name": "Sample tech"})
    assert got.status_code == 200, got.text
    (place,) = got.json()["places"]
    assert place["placed_by"] == "Sample tech" and place["placed_at"].startswith("2026-12-27")
    assert place["catalog_number"] == "1756-L83E/B"
    assert c.put(url, json={"catalog_number": "A-1", "x": 2, "y": 0, "z": 0, "your_name": "s"}).status_code == 422
    assert c.put(url, json={"catalog_number": "  ", "x": 0, "y": 0, "z": 0, "your_name": "s"}).status_code == 422
    assert c.delete(url, params={"catalog_number": "1756-L83E/B"}).json()["places"] == []


def test_the_role_that_gets_no_spares_gets_no_places_and_places_none(fake):
    fake.places["A-1"] = N(catalog_number="A-1", x=0, y=0, z=0, placed_by_name="s", placed_at=AT)
    fake.role["is"] = "operator"
    c, _ = client_for(line_3d.router, scopes=WRITE)
    url = f"/machines/{MACHINE}/part-places"
    assert c.get(url).json() == {"places": [], "can_place": False}
    assert c.put(url, json={"catalog_number": "A-1", "x": 0, "y": 0, "z": 0, "your_name": "s"}).status_code == 403
    assert c.delete(url, params={"catalog_number": "A-1"}).status_code == 403
    assert "A-1" in fake.places
    reader, _ = client_for(line_3d.router, scopes=READ)
    assert reader.put(url, json={"catalog_number": "A-1", "x": 0, "y": 0, "z": 0, "your_name": "s"}).status_code == 403
