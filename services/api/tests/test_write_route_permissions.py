"""Every write route and its permission check (brief 206).

Lists every POST/PUT/PATCH/DELETE route of the real app. A route is *checked* when `require_permission` is in its
dependency tree. The reviewed inventory (`permission_inventory.json`) records, for every write route, whether it is
checked or still waits for a check, and why:

  checked      has `require_permission` (the matrix decides)
  pending      a matrix area (tickets, projects, line book, routing, connections, plant settings) owned by another brief:
               it needs `Depends(require_permission("..."))`, the action is written next to it. Listed in the PR's integration notes.
  scope_only   outside the matrix: guarded by an API scope alone (own records, imports, reports...) or public by design
               (tokened links, the public lookup, collector ingest, OEM portal)

The test fails when a NEW write route is not in the inventory (so it cannot ship without someone deciding), when a route is
`checked`/`pending` in the file but its dependency says otherwise, and when the file lists a route that no longer exists.
To regenerate after a deliberate change: `python services/api/tests/test_write_route_permissions.py --write`.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from api.core.permissions import permission_actions
from api.main import create_app

INVENTORY = Path(__file__).with_name("permission_inventory.json")
WRITE = {"POST", "PUT", "PATCH", "DELETE"}

#: path regex -> permission action, for matrix areas owned by other briefs (what each pending route needs).
PENDING_RULES: list[tuple[str, str]] = [
    (r"^/tickets/\{[^}]+\}/(take|hand-back|reassign|hand-off|route)$", "tickets.assign"),
    (r"^/ticket-signoffs/\{[^}]+\}/release$", "tickets.close"),
    (r"^/plants/\{[^}]+\}/tickets$", "tickets.create"),
    (r"^/tickets/\{[^}]+\}/comments", "tickets.comment"),
    (r"^/tickets/\{[^}]+\}/(close|status)$", "tickets.close"),
    (r"^/(plants/\{[^}]+\}/)?teams", "routing.edit"),
    (r"^/teams/", "routing.edit"),
    (r"^/plants/\{[^}]+\}/routing/", "routing.edit"),
    (r"^/plants/\{[^}]+\}/access-links", "routing.edit"),
    (r"^/access-links/", "routing.edit"),
    (r"^/(project-board|projects)", "projects.edit"),
    (r"^/(plants/\{[^}]+\}/)?(project-board|projects)", "projects.edit"),
    (r"^/(book|line-book|lines/\{[^}]+\}/book|machines/\{[^}]+\}/book)", "line_book.edit_general"),
    (r"^/(plants|lines)/\{[^}]+\}/connections", "connections.edit"),
    (r"^/connections", "connections.edit"),
    (r"^/tickets/\{[^}]+\}/(assignees|owner)$", "tickets.assign"),
    (r"^/tickets/\{[^}]+\}/(following|attachments|links)", "tickets.comment"),
    (r"^/plants(/\{[^}]+\})?$", "plant_settings.edit"),
    (r"^/tickets", "tickets.create"),
]


def _flat(routes):
    """FastAPI 0.168 keeps included routers lazy: walk them to the effective routes."""
    from fastapi import routing
    for r in routes:
        if isinstance(r, routing._IncludedRouter):
            yield from _flat(r.effective_candidates())
        else:
            yield r


def write_routes(app) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for route in _flat(app.routes):
        methods = getattr(route, "methods", None)
        dependant = getattr(route, "dependant", None)
        if not methods or dependant is None:
            continue
        for m in sorted(methods & WRITE):
            out[f"{m} {route.path}"] = {"actions": sorted(permission_actions(dependant))}
    return out


def classify(key: str, found: dict) -> dict:
    if found["actions"]:
        return {"status": "checked", "actions": found["actions"]}
    path = key.split(" ", 1)[1]
    if path.startswith("/public/") or "/public/" in path:
        return {"status": "scope_only", "why": "public by design: the token is the access"}
    for rx, action in PENDING_RULES:
        if re.search(rx, path):
            return {"status": "pending", "needs": action}
    return {"status": "scope_only", "why": "outside the matrix: an API scope decides"}


def build() -> dict[str, dict]:
    return {k: classify(k, v) for k, v in sorted(write_routes(create_app()).items())}


def test_every_write_route_is_in_the_reviewed_inventory_and_the_inventory_is_true():
    saved = json.loads(INVENTORY.read_text(encoding="utf-8"))
    now = build()
    new = sorted(set(now) - set(saved))
    gone = sorted(set(saved) - set(now))
    assert not new, "write routes with no reviewed permission decision (add require_permission, or regenerate the inventory on purpose):\n" + "\n".join(new)
    assert not gone, "inventory lists routes that no longer exist (regenerate it):\n" + "\n".join(gone)
    wrong = [k for k in now if saved[k]["status"] == "checked" and now[k]["status"] != "checked"]
    assert not wrong, "routes that lost their permission check:\n" + "\n".join(wrong)
    stale = [k for k in now if now[k]["status"] == "checked" and saved[k]["status"] != "checked"]
    assert not stale, "routes now checked: regenerate the inventory so the progress is recorded:\n" + "\n".join(stale)


def test_a_new_unchecked_write_route_fails_the_test():
    from fastapi import APIRouter
    app = create_app()
    r = APIRouter()

    @r.post("/brand-new-write-route")
    def endpoint():
        return {}

    app.include_router(r)
    saved = json.loads(INVENTORY.read_text(encoding="utf-8"))
    assert "POST /brand-new-write-route" in set(write_routes(app)) - set(saved)


def test_the_routes_this_brief_owns_are_all_checked():
    saved = json.loads(INVENTORY.read_text(encoding="utf-8"))
    mine = [k for k in saved if re.search(r"/settings/(permissions|links)|/plants/\{plant_id\}/security", k)]
    assert len(mine) == 4, mine
    assert all(saved[k]["status"] == "checked" for k in mine), mine


if __name__ == "__main__":
    if "--write" in sys.argv:
        INVENTORY.write_text(json.dumps(build(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {INVENTORY}")
