"""Brief 330: removing someone or changing their role counts on their very next request, on every instance. So the
production lookups remember nothing: an instance that did not take the change must still see it."""
from __future__ import annotations

from api.core import deprovision, self_serve


def test_the_production_activity_check_asks_every_time(monkeypatch):
    answers = iter([True, False])
    monkeypatch.setattr(deprovision, "store_loader", lambda engine: lambda t, u: next(answers))
    monkeypatch.setattr(deprovision, "_lookups", {})
    monkeypatch.setattr("store.make_engine", lambda url: object())
    lookup = deprovision.lookup_for_url("postgresql://sample")
    assert lookup("t", "u") is True
    assert lookup("t", "u") is False


def test_the_production_company_lookup_asks_every_time(monkeypatch):
    answers = iter([{"t1": "member"}, {}])
    monkeypatch.setattr(self_serve.StoreMemberships, "_load", lambda self, user: next(answers))
    monkeypatch.setattr(self_serve, "_lookups", {})
    monkeypatch.setattr("store.make_engine", lambda url: object())
    lookup = self_serve.lookup_for_url("postgresql://sample")
    user = "00000000-0000-0000-0000-000000000001"
    assert lookup(user) == {"t1": "member"}
    assert lookup(user) == {}
