"""store.permissions pure rules (brief 206): fixed defaults, tighten-only overrides, safety floors. No database."""
from __future__ import annotations

import uuid

import pytest

from store import permissions as p
from store.errors import StoreInvalidInput

T1, T2 = uuid.UUID(int=1), uuid.UUID(int=2)


def can(role, action, overrides=(), teams=(), admin=False):
    return p.is_allowed(action, role=role, team_ids=frozenset(teams), tenant_admin=admin,
                        overrides=[p.Override(*o) for o in overrides])


def test_every_action_has_known_roles_and_a_label():
    assert p.ACTIONS, "matrix is empty"
    for key, a in p.ACTIONS.items():
        assert key == a.key and a.label and a.domain in p.DOMAINS
        assert a.default <= frozenset(p.ROLES), key
        assert a.default, f"{key} has no default role"


def test_the_matrix_covers_every_area_in_the_brief():
    domains = {a.domain for a in p.ACTIONS.values()}
    assert domains == {"tickets", "projects", "line_book", "routing", "connections", "plant_settings"}
    for key in ("tickets.create", "tickets.comment", "tickets.assign", "tickets.close", "tickets.see_restricted",
                "projects.edit", "projects.post_status", "line_book.edit_general", "line_book.propose_change",
                "routing.edit", "connections.edit", "plant_settings.edit"):
        assert key in p.ACTIONS
    for section in p.CONTROLLED_SECTIONS:
        assert f"line_book.approve.{section}" in p.ACTIONS


def test_defaults_per_role():
    assert can("maintenance", "tickets.create") and can("quality", "tickets.comment")
    assert can("quality", "tickets.see_restricted") and not can("maintenance", "tickets.see_restricted")
    assert not can("maintenance", "routing.edit") and can("manager", "routing.edit")
    assert can("controls", "connections.edit") and not can("quality", "connections.edit")
    assert can("quality", "line_book.approve.safety") and not can("maintenance", "line_book.approve.safety")
    assert can("controls", "line_book.approve.plc_version") and not can("operator-ish", "tickets.create")


def test_unknown_action_or_role_is_refused():
    assert not can("manager", "tickets.teleport")
    assert not can(None, "tickets.create")
    assert not can("janitor", "tickets.create")


def test_tenant_admin_always_passes_so_tightening_never_locks_everyone_out():
    assert can("quality", "plant_settings.edit", admin=True)
    assert can(None, "routing.edit", overrides=[("routing.edit", "manager", None)], admin=True)


def test_override_tightens_a_role():
    assert can("maintenance", "tickets.close")
    assert not can("maintenance", "tickets.close", overrides=[("tickets.close", "maintenance", None)])
    assert can("controls", "tickets.close", overrides=[("tickets.close", "maintenance", None)])


def test_team_scoped_override_only_hits_members_of_that_team():
    ov = [("tickets.assign", "maintenance", T1)]
    assert not can("maintenance", "tickets.assign", ov, teams=[T1])
    assert can("maintenance", "tickets.assign", ov, teams=[T2])
    assert can("maintenance", "tickets.assign", ov, teams=[])


def test_overrides_can_never_loosen():
    with pytest.raises(StoreInvalidInput):
        p.check_override("routing.edit", "maintenance", None)           # not a default role: that would add it
    with pytest.raises(StoreInvalidInput):
        p.check_override("tickets.nope", "manager", None)
    with pytest.raises(StoreInvalidInput):
        p.check_override("tickets.create", "janitor", None)
    p.check_override("tickets.create", "maintenance", None)             # removing a default role is fine


def test_safety_floor_keeps_an_approver_for_every_controlled_section():
    for section in p.CONTROLLED_SECTIONS:
        a = p.ACTIONS[f"line_book.approve.{section}"]
        assert a.floor and a.floor <= a.default, section
        # every role outside the floor may be tightened away, none inside it
        p.check_override_set([p.Override(a.key, r, None) for r in sorted(a.default - a.floor)])
        for r in a.floor:
            with pytest.raises(StoreInvalidInput):
                p.check_override(a.key, r, None)


def test_safety_actions_keep_their_named_floor_roles():
    floor = p.ACTIONS["line_book.approve.safety"].floor
    assert "quality" in floor
    with pytest.raises(StoreInvalidInput):
        p.check_override("line_book.approve.safety", "quality", None)
    with pytest.raises(StoreInvalidInput):
        p.check_override_set([p.Override("line_book.approve.safety", "quality", None)])


def test_matrix_view_marks_overrides_and_admin_only_rows():
    view = p.matrix_view([p.Override("tickets.close", "maintenance", None)])
    row = next(r for r in view if r["action"] == "tickets.close")
    assert row["roles"]["maintenance"] == {"allowed": False, "default": True, "tightened": True, "locked": False}
    assert row["roles"]["quality"]["allowed"] in (True, False)
    assert all(set(r["roles"]) == set(p.ROLES) for r in view)
    assert any(r["action"] == "line_book.approve.safety" and r["roles"]["quality"]["locked"] for r in view)


def test_persona_maps_to_role():
    assert p.role_for_persona("engineer") == "line_owner"
    assert p.role_for_persona("manager") == "manager"
    assert p.role_for_persona("quality") == "quality"
    assert p.role_for_persona("nonsense") is None


def test_session_timeout_bounds():
    assert p.check_session_timeout(480) == 480
    for bad in (5, 14, 1441, 100000, "x", None, True):
        with pytest.raises(StoreInvalidInput):
            p.check_session_timeout(bad)


def test_link_defaults_are_30_days_for_boards_and_7_for_guests():
    assert p.default_link_days("board") == 30
    assert p.default_link_days("guest") == 7
    with pytest.raises(StoreInvalidInput):
        p.default_link_days("carrier-pigeon")
    assert p.link_days("board", None) == 30 and p.link_days("guest", None) == 7
    assert p.link_days("guest", 3) == 3
    assert p.link_days("guest", 99) == 14           # the guest cap from brief 200
    assert p.link_days("board", 90) == 90 and p.link_days("board", 9999) == 365


def test_idp_group_mapping():
    m = {"Plant-Quality": "quality", "Plant-Controls": "controls", "Plant-Admins": "admin"}
    assert p.map_idp_groups(["Plant-Quality", "other"], m) == "quality"
    assert p.map_idp_groups(["plant-controls"], m) == "controls"            # case-insensitive
    assert p.map_idp_groups(["Plant-Admins", "Plant-Quality"], m) == "admin"   # the most privileged wins
    assert p.map_idp_groups(["unknown"], m) is None
    assert p.map_idp_groups([], m) is None


def test_device_type_from_user_agent():
    assert p.device_type("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)") == "phone"
    assert p.device_type("Mozilla/5.0 (Linux; Android 14; Pixel 8) Mobile Safari") == "phone"
    assert p.device_type("Mozilla/5.0 (iPad; CPU OS 17_0)") == "tablet"
    assert p.device_type("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120") == "desktop"
    assert p.device_type("python-requests/2.31") == "script"
    assert p.device_type(None) == "unknown"
