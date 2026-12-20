"""Per-route-module access inventories (brief 298).

``tests/inventory/<module>.json`` holds the reviewed decisions of ONE route module::

    {"read":  {"/path": "matrix|self|own|public|shared"},          (test_read_route_access.py, brief 230)
     "write": {"POST /path": {"status": "checked|pending|scope_only", ...}}}   (test_write_route_permissions.py, brief 206)

A branch that adds ``routes/foo.py`` adds ``inventory/foo.json`` and touches no file another branch touches, so two
parallel branches never conflict here. ``<module>`` is the module that defines the endpoint (``api.routes.foo`` is
``foo``; a route defined outside ``routes/`` is the dotted name without ``api.``, dots as ``_``: ``core_security_routes``).
"""
from __future__ import annotations

import json
from pathlib import Path

DIR = Path(__file__).with_name("inventory")


def flat_routes(routes):
    """FastAPI 0.168 keeps included routers lazy: walk them to the effective routes."""
    from fastapi import routing

    for r in routes:
        if isinstance(r, routing._IncludedRouter):
            yield from flat_routes(r.effective_candidates())
        else:
            yield r


def module_of(route) -> str:
    mod = getattr(getattr(route, "endpoint", None), "__module__", None) or "main"
    mod = mod.removeprefix("api.").removeprefix("routes.")
    return mod.replace(".", "_")


def route_modules(app) -> dict[str, str]:
    """``"METHOD /path"`` and ``"GET /path"`` -> module, for every route of the app."""
    out: dict[str, str] = {}
    for route in flat_routes(app.routes):
        for m in sorted(getattr(route, "methods", None) or []):
            out[f"{m} {route.path}"] = module_of(route)
    return out


def load(section: str) -> dict:
    """All saved decisions of one section ("read" or "write"), merged from every module file."""
    merged: dict = {}
    for f in sorted(DIR.glob("*.json")):
        part = json.loads(f.read_text(encoding="utf-8")).get(section, {})
        dup = sorted(set(part) & set(merged))
        assert not dup, f"{f.name}: decided twice (also in another inventory file): {dup}"
        merged.update(part)
    return merged


def write(section: str, decisions: dict, owner_of: dict[str, str], key_for_owner=lambda k: k) -> list[str]:
    """Rewrite one section of every module file from ``decisions`` (key -> value); the other section is kept."""
    by_module: dict[str, dict] = {}
    for key, value in decisions.items():
        by_module.setdefault(owner_of[key_for_owner(key)], {})[key] = value
    DIR.mkdir(exist_ok=True)
    written = []
    for name in sorted(set(by_module) | {f.stem for f in DIR.glob("*.json")}):
        f = DIR / f"{name}.json"
        saved = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        if name in by_module:
            saved[section] = dict(sorted(by_module[name].items()))
        else:
            saved.pop(section, None)
        if saved:
            f.write_text(json.dumps(dict(sorted(saved.items())), indent=1) + "\n", encoding="utf-8", newline="\n")
            written.append(f.name)
        else:
            f.unlink()
    return written
