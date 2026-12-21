"""Routers register themselves (brief 298): adding ``routes/foo.py`` edits no other file."""
from __future__ import annotations

import re
import sys
import types

import pytest
from fastapi import APIRouter, FastAPI

from api import registry
from api.main import create_app
from inventory_files import flat_routes


def test_every_route_module_is_included_or_listed_as_not_registered():
    app = create_app()
    on_disk = {m.name for m in registry.pkgutil.iter_modules(registry.routes.__path__) if not m.ispkg}
    assert set(registry.route_modules()) | registry.HELPERS | registry.NOT_REGISTERED == on_disk
    assert not (registry.HELPERS & registry.NOT_REGISTERED)
    assert app.routes


def test_helpers_add_no_router_of_their_own_and_unregistered_modules_still_have_one():
    registered = {id(r) for n in registry.route_modules() for r in registry.routers_of(n)}
    for name in registry.HELPERS:
        mod = __import__(f"api.routes.{name}", fromlist=["x"])
        own = getattr(mod, "router", None)
        # a helper may add endpoints to another module's router (weekly_review_meeting does); it may not carry a router nobody includes
        assert own is None or id(own) in registered, f"{name} has a router of its own: take it out of HELPERS"
    for name in registry.NOT_REGISTERED:
        assert registry.routers_of(name), name


def test_a_module_without_a_router_fails_startup_by_name_a_router_fails_startup_by_name(monkeypatch):
    fake = types.ModuleType("api.routes.zz_no_router")
    monkeypatch.setitem(sys.modules, "api.routes.zz_no_router", fake)
    monkeypatch.setattr(registry, "route_modules", lambda: ["zz_no_router"])
    with pytest.raises(RuntimeError, match=r"api\.routes\.zz_no_router defines no `router"):
        registry.include_route_modules(FastAPI())


def test_public_router_is_included_after_router_and_a_lone_public_router_is_not_enough(monkeypatch):
    mod = types.ModuleType("api.routes.zz_two")
    mod.router, mod.public_router = APIRouter(), APIRouter()
    monkeypatch.setitem(sys.modules, "api.routes.zz_two", mod)
    assert registry.routers_of("zz_two") == [mod.router, mod.public_router]
    only_public = types.ModuleType("api.routes.zz_public")
    only_public.public_router = APIRouter()
    monkeypatch.setitem(sys.modules, "api.routes.zz_public", only_public)
    with pytest.raises(RuntimeError):
        registry.routers_of("zz_public")


def test_ingest_and_public_lookup_come_first():
    assert registry.route_modules()[:2] == ["ingest", "public_lookup"]


def _pattern(path: str) -> re.Pattern:
    return re.compile("^" + re.sub(r"\{[^}]+:path\}", ".+", re.sub(r"\{[^}]+\}", "[^/]+", path)) + "$")


def test_no_route_hides_behind_an_earlier_one_so_registration_order_never_matters():
    seen: list[tuple[set[str], str, re.Pattern]] = []
    shadowed: list[str] = []
    for r in flat_routes(create_app().routes):
        methods, path = set(getattr(r, "methods", None) or ()), getattr(r, "path", "")
        sample = re.sub(r"\{[^}]+\}", "x", path)
        for m2, p2, rx in seen:
            if p2 != path and methods & m2 and rx.match(sample):
                shadowed.append(f"{sorted(methods)} {path} is matched first by {p2}")
        seen.append((methods, path, _pattern(path)))
    assert not shadowed, "\n".join(shadowed)
