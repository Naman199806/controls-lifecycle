"""Router discovery (brief 298): a route module registers itself by defining ``router`` (and ``public_router``).

Adding a route file used to mean editing two long lines in ``main.py``, so every parallel branch that added a route
conflicted with every other. Now ``routes/<name>.py`` is picked up by name; nothing else is edited.

  * A module under ``routes/`` must define ``router`` (an ``APIRouter``). ``public_router`` is optional and is included
    right after it. A module with neither fails startup with the module's name; it is never skipped silently.
  * A module that is only a helper (no endpoints) is listed in ``HELPERS`` below: that is a deliberate, reviewed list.
  * Order is alphabetical by module name, except ``FIRST``. Order matters only when two routes can match the same URL,
    so ``tests/test_router_registry.py`` fails when one route shadows another.
"""
from __future__ import annotations

import importlib
import pkgutil

from fastapi import APIRouter, FastAPI

from . import routes

#: Included before everything else: these own paths other routers might otherwise capture.
FIRST: tuple[str, ...] = ("ingest", "public_lookup")

#: Modules in ``routes/`` that hold helpers, not endpoints. Do not add a route module here.
HELPERS: frozenset[str] = frozenset({"ingest_registry", "weekly_review_meeting"})


#: Route modules that exist but were never included in the app before this registry (found by brief 298). They stay
#: unregistered so this change adds no endpoint; the lead decides each (SCIM and the public trust request are
#: internet-facing). To switch one on, delete its name here and add its access decisions (the two inventories).
NOT_REGISTERED: frozenset[str] = frozenset({"it_self_check", "live_alerts", "scim", "sso_metadata", "trust"})


def route_modules() -> list[str]:
    """Every module name under ``routes/`` that must export a router, in registration order."""
    names = sorted(m.name for m in pkgutil.iter_modules(routes.__path__) if not m.ispkg and m.name not in HELPERS and m.name not in NOT_REGISTERED)
    return [n for n in FIRST if n in names] + [n for n in names if n not in FIRST]


def routers_of(name: str) -> list[APIRouter]:
    module = importlib.import_module(f"{routes.__name__}.{name}")
    found = [getattr(module, attr) for attr in ("router", "public_router") if isinstance(getattr(module, attr, None), APIRouter)]
    if not found or not isinstance(getattr(module, "router", None), APIRouter):
        raise RuntimeError(
            f"api.routes.{name} defines no `router = APIRouter(...)`. Every module in routes/ registers itself through "
            f"`router` (and optionally `public_router`); if this one only holds helpers, add it to HELPERS in api/registry.py."
        )
    return found


def include_route_modules(app: FastAPI, *, exclude: frozenset[str] = frozenset()) -> list[str]:
    """Include every discovered router on ``app``. Returns the module names, for tests and the startup log."""
    done: list[str] = []
    for name in route_modules():
        if name in exclude:
            continue
        for r in routers_of(name):
            app.include_router(r)
        done.append(name)
    return done
