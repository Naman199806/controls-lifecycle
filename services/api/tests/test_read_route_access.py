"""Every read route has an access decision (brief 230), as every write route has one (brief 206).

``read_access_inventory.json`` records each GET route in the OpenAPI document:

  matrix    in ``routes.access.READ_RULES``: a department's, a person's or an admin-only record, decided by rules.access
  self      returns other people's data and checks for itself (the org's ``can_see``, or an owner/admin check)
  own       only the caller's own records
  public    no sign-in: the token in the address is the access, or there is nothing private
  shared    plant, line, machine and catalog records every department opens (tenant RLS and API scopes still apply)

A new read route fails this test until someone decides which it is. Regenerate after a deliberate change with
``python services/api/tests/test_read_route_access.py --write``, then check the new lines by hand.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from api.main import create_app
from api.routes.access import READ_RULES

INVENTORY = Path(__file__).with_name("read_access_inventory.json")

#: First match wins. Only used to propose a status when regenerating.
PROPOSE = [
    ("public", r"^/(public/|health$|ready$|auth/sso/discover$|embed/frame-policy$)"),
    ("self", r"^/(org($|/)|contribution/|my-team|goals|audit($|/)|tenant/|settings/security/sso$|settings/compliance$|security/audit-log/)"),
    ("own", r"^/(me/|access/|tenants/(me|active)$|settings/permissions$|book/acks/mine$)"),
]


def read_routes(app) -> list[str]:
    return sorted(path for path, item in app.openapi()["paths"].items() if "get" in item)


def propose(path: str) -> str:
    if path in READ_RULES:
        return "matrix"
    return next((status for status, rx in PROPOSE if re.search(rx, path)), "shared")


def test_every_read_route_has_a_reviewed_decision():
    saved = json.loads(INVENTORY.read_text(encoding="utf-8"))
    now = read_routes(create_app())
    new, gone = sorted(set(now) - set(saved)), sorted(set(saved) - set(now))
    assert not new, "read routes with no access decision (add a READ_RULES entry or record one):\n" + "\n".join(new)
    assert not gone, "inventory lists routes that no longer exist:\n" + "\n".join(gone)
    assert set(saved.values()) <= {"matrix", "self", "own", "public", "shared"}


def test_the_matrix_entries_and_the_enforcement_agree():
    saved = json.loads(INVENTORY.read_text(encoding="utf-8"))
    assert {p for p, s in saved.items() if s == "matrix"} == set(READ_RULES)


def test_a_route_naming_a_department_or_another_person_is_never_just_shared():
    saved = json.loads(INVENTORY.read_text(encoding="utf-8"))
    named = [p for p, s in saved.items() if s == "shared" and re.search(r"\{(person_id|user_id|department_key|department_id)\}", p)]
    assert not named, named


def test_a_new_read_route_fails_the_test():
    from fastapi import APIRouter

    app = create_app()
    r = APIRouter()

    @r.get("/brand-new-read-route")
    def endpoint():
        return {}

    app.include_router(r)
    assert "/brand-new-read-route" in set(read_routes(app)) - set(json.loads(INVENTORY.read_text(encoding="utf-8")))


if __name__ == "__main__":
    if "--write" in sys.argv:
        INVENTORY.write_text(json.dumps({p: propose(p) for p in read_routes(create_app())}, indent=1) + "\n",
                             encoding="utf-8", newline="\n")
        print(f"wrote {INVENTORY}")
