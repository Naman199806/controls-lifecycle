"""One source at a time (brief 373): the routes without a database. The real flow on Postgres is
tests/e2e/test_one_source.py. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

from api.routes import one_source as route
from cov267_api_helpers import WRITE, client_for, install_session

LID, CID = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
T0 = NOW - timedelta(days=1)


def _setup(monkeypatch):
    install_session(monkeypatch)
    saved: list = []

    def choose(s, line_id, start, end, **kw):
        saved.append((start, end, kw))

    made = [N(id=CID, start=T0, end=T0 + timedelta(hours=2), reason="Counter replaced", chosen_by="Sample Lead",
              created_at=NOW, undone_at=None, undone_by=None)]
    monkeypatch.setattr(route, "repo", N(
        pieces=lambda s, l, a, b: [("export", T0, T0 + timedelta(hours=2)),
                                   ("live", T0 + timedelta(hours=2), T0 + timedelta(hours=8))],
        choices=lambda s, l: made, export_present=lambda s, l, a, b: True, choose_export=choose, undo=lambda s, l, c, name: saved.append((c, name))))
    c, _ = client_for(route.router, scopes=WRITE)
    c.app.dependency_overrides[route.get_now] = lambda: NOW
    return c, saved


def test_says_which_source_and_where_it_changes(monkeypatch):
    c, _ = _setup(monkeypatch)
    got = c.get(f"/lines/{LID}/data-source").json()
    assert got["source"] == "both"
    assert [(x["source"], x["chosen"]) for x in got["stretches"]] == [("export", True), ("live", False)]
    assert got["choices"][0]["name"] == "Sample Lead"
    assert c.get(f"/lines/{LID}/data-source", params={"from": NOW.isoformat()}).status_code == 422


def test_a_choice_is_made_and_undone_by_name(monkeypatch):
    c, saved = _setup(monkeypatch)
    body = {"from": T0.isoformat(), "to": NOW.isoformat(), "reason": "Counter replaced", "name": "Sample Lead"}
    assert c.post(f"/lines/{LID}/data-source/choices", json=body).status_code == 201
    assert saved[0][2] == {"reason": "Counter replaced", "name": "Sample Lead"}
    r = c.post(f"/lines/{LID}/data-source/choices/{CID}/undo", json={"name": "Sample Lead"})
    assert r.status_code == 200 and saved[1] == (CID, "Sample Lead")
    far = dict(body, to=(NOW + timedelta(days=900)).isoformat())
    assert c.post(f"/lines/{LID}/data-source/choices", json=far).status_code == 422

