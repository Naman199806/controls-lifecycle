"""Persona rules that need no database (brief 104)."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from store import personas as ps
from store.errors import StoreInvalidInput


def test_default_persona_follows_the_tenant_role():
    assert ps.default_persona("owner") == "manager"
    assert ps.default_persona("admin") == "manager"
    assert ps.default_persona("member") == "engineer"
    assert ps.default_persona("viewer") == "engineer"
    assert ps.default_persona(None) == "engineer"


def test_persona_and_line_role_validation():
    for p in ps.PERSONAS:
        ps.check_persona(p)
    with pytest.raises(StoreInvalidInput):
        ps.check_persona("operator")
    for r in ps.LINE_ROLES:
        ps.check_line_role(r)
    with pytest.raises(StoreInvalidInput):
        ps.check_line_role("boss")


def _a(line, role, minute):
    return ps.LineAssignment(line_id=line, user_id=uuid4(), role=role,
                             created_at=datetime(2026, 12, 8, 8, minute, tzinfo=timezone.utc))


def test_home_line_is_the_chosen_one_else_the_first_owned_line():
    l1, l2, l3 = uuid4(), uuid4(), uuid4()
    member_first = [_a(l1, "member", 1), _a(l2, "owner", 5), _a(l3, "owner", 2)]
    assert ps.resolve_home_line(None, member_first) == l3          # owned lines before member lines, oldest first
    assert ps.resolve_home_line(l1, member_first) == l1            # an explicit choice wins
    assert ps.resolve_home_line(None, [_a(l1, "member", 1)]) == l1
    assert ps.resolve_home_line(None, []) is None
