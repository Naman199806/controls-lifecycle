"""Every write route and who may call it (briefs 206 and 328).

Lists every POST/PUT/PATCH/DELETE route of the real app and holds it to the reviewed table in
``api/core/write_rules.py``. The inventory (``inventory/<route module>.json``, "write" section, brief 298) and the
"Who can change what" table of ``docs/pilot/security-overview.md`` are generated from that table. The test fails when a
NEW write route has no group, when the table lists a route that no longer exists, when a route's own
``require_permission`` disagrees with the table, and when the inventory or the document is stale.
To regenerate after a deliberate change: ``python services/api/tests/test_write_route_permissions.py --write``.
"""
from __future__ import annotations

import sys
from pathlib import Path

from store import permissions as matrix

from api.core.permissions import permission_actions
from api.core.write_rules import RULE_TEXT, RULES
from api.main import create_app
from inventory_files import flat_routes as _flat, load, route_modules, write as write_inventory

WRITE = {"POST", "PUT", "PATCH", "DELETE"}
DOC = Path(__file__).resolve().parents[3] / "docs" / "pilot" / "security-overview.md"
START, END = "<!-- write-access:start (generated, do not edit) -->", "<!-- write-access:end -->"


def write_routes(app) -> dict[str, set[str]]:
    """``"METHOD /path"`` -> the actions the route checks for itself."""
    out: dict[str, set[str]] = {}
    for route in _flat(app.routes):
        methods = getattr(route, "methods", None)
        dependant = getattr(route, "dependant", None)
        if not methods or dependant is None:
            continue
        for m in sorted(methods & WRITE):
            out[f"{m} {route.path}"] = permission_actions(dependant)
    return out


def decisions() -> dict[str, dict]:
    out = {}
    for key, rule in sorted(RULES.items()):
        out[key] = {"group": rule.group, **({"action": rule.action} if rule.action else {}),
                    **({"why": RULE_TEXT[rule.why]} if rule.why else {})}
    return out


# ---- the table in the security overview ------------------------------------------------------------------------------

#: column -> (matrix role, tenant owner or admin, only an operator or viewer on their lines, tenant viewer)
COLUMNS = (("Owner, admin", None, True, False, False), ("Plant manager", "manager", False, False, False),
           ("Maintenance", "maintenance", False, False, False), ("Line owner (member default)", "line_owner", False, False, False),
           ("Quality", "quality", False, False, False), ("Controls", "controls", False, False, False),
           ("Operator", "line_owner", False, True, False), ("Viewer", None, False, False, True))


def _may(action: str | None, role, admin: bool, floor_only: bool, viewer: bool) -> bool:
    if viewer:
        return False
    if action is None:
        return True
    return matrix.is_allowed(action, role=role, tenant_admin=admin, floor_only=floor_only)


def _area(module: str) -> str:
    return module.removeprefix("core.").removeprefix("core_").replace("_", " ")


def render_table(saved: dict[str, dict], owner_of: dict[str, str]) -> str:
    """Role against what they can change, from the inventory alone."""
    groups: dict[tuple[str, str], list[str]] = {}
    for key, d in saved.items():
        groups.setdefault((d["group"], d.get("action") or d.get("why") or ""), []).append(owner_of[key])

    def areas(mods: list[str]) -> str:
        return f"{len(mods)}: " + ", ".join(sorted({_area(m) for m in mods}))

    head = "| What can be changed | " + " | ".join(c[0] for c in COLUMNS) + " | Routes: areas |"
    lines = [START, "", head, "|" + "---|" * (len(COLUMNS) + 2)]
    for group, title in (("company", "Company setting"), ("plant", "Plant setup"), ("floor", "Floor work"), ("own", "Own record")):
        for (g, action), mods in sorted(groups.items()):
            if g != group:
                continue
            spec = matrix.ACTIONS.get(action)
            label = spec.label if spec else matrix.ADMIN_ONLY_LABEL.get(action, "")
            what = f"{title}: {label[0].lower() + label[1:]}" if label else title
            cells = ["yes" if _may(action or None, *c[1:]) else "no" for c in COLUMNS]
            if group == "own":
                cells[-1] = "preferences only"
            lines.append(f"| {what} | " + " | ".join(cells) + f" | {areas(mods)} |")
    lines += ["", "| Keeps its own rule | Routes: areas |", "|---|---|"]
    lines += [f"| {why} | {areas(mods)} |" for (g, why), mods in sorted(groups.items()) if g == "rule"]
    return "\n".join([*lines, "", END])


def _doc_block(text: str) -> str:
    return text[text.index(START):text.index(END) + len(END)]


# ---- tests -----------------------------------------------------------------------------------------------------------

def test_every_write_route_has_a_group():
    app = create_app()
    routes = write_routes(app)
    new = sorted(set(routes) - set(RULES))
    gone = sorted(set(RULES) - set(routes))
    assert not new, "write routes with no group (add them to api/core/write_rules.py):\n" + "\n".join(new)
    assert not gone, "write_rules lists routes that no longer exist:\n" + "\n".join(gone)


def test_the_table_agrees_with_what_routes_check_themselves_and_uses_real_actions():
    for key, own in write_routes(create_app()).items():
        rule = RULES[key]
        if own:
            assert rule.action in own, (key, rule.action, own)
    for key, rule in RULES.items():
        if rule.group == "company":
            assert rule.action in matrix.ADMIN_ONLY, key
        if rule.group == "plant":
            assert rule.action in matrix.SETUP_ACTIONS, key
        if rule.action:
            assert rule.action in matrix.ACTIONS or rule.action in matrix.ADMIN_ONLY, key
        if rule.group == "floor" and rule.action:            # floor work: every member keeps it, operators included
            assert rule.action not in matrix.SETUP_ACTIONS, key


def test_a_new_write_route_without_a_group_fails():
    from fastapi import APIRouter
    app = create_app()
    r = APIRouter()

    @r.post("/brand-new-write-route")
    def endpoint():
        return {}

    app.include_router(r)
    assert set(write_routes(app)) - set(RULES) == {"POST /brand-new-write-route"}


def test_the_inventory_records_the_table():
    assert load("write") == decisions(), "regenerate: python services/api/tests/test_write_route_permissions.py --write"


def test_the_security_overview_table_is_generated_from_the_inventory():
    want = render_table(load("write"), route_modules(create_app()))
    assert _doc_block(DOC.read_text(encoding="utf-8")) == want, "regenerate with --write"


if __name__ == "__main__":
    if "--write" in sys.argv:
        owners = route_modules(create_app())
        print("wrote", len(write_inventory("write", decisions(), owners)), "inventory files")
        text = DOC.read_text(encoding="utf-8")
        DOC.write_text(text.replace(_doc_block(text), render_table(load("write"), owners)), encoding="utf-8", newline="\n")
