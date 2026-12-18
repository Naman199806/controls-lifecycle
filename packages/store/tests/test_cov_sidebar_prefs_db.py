"""Coverage for store.sidebar_prefs: the pure checks, own-row prefs under RLS, and a plant admin's defaults."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import lines, plants, sidebar_prefs as sp, tenant_session
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenants import TenantForbidden


def member(engine, tenant_id, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenant_id, "u": uid, "r": role})
    return uid


# ---- pure ------------------------------------------------------------------------------------------------

HOME = {"key": "home"}


def test_check_prefs_keeps_home_first_and_cleans_labels():
    out = sp.check_prefs([HOME, {"key": "tickets", "label": "  Jobs ", "group": "Daily"}, {"key": "spares"}], ["Daily"])
    assert out == {"pins": [{"key": "home"}, {"key": "tickets", "label": "Jobs", "group": "Daily"}, {"key": "spares"}],
                   "groups": ["Daily"]}


@pytest.mark.parametrize("pins,groups,field", [
    ([HOME], [f"g{i}" for i in range(sp.MAX_GROUPS + 1)], "groups"),
    ([HOME], ["", ], "groups"),
    ([HOME], ["x" * (sp.MAX_LABEL + 1)], "groups"),
    ([HOME], ["Same", "same"], "groups"),
    ([{"key": "tickets"}], [], "pins"),                                         # Home must come first
    ([], [], "pins"),
    ([HOME, {"key": "Bad Key"}], [], "pins"),
    ([HOME, {"key": "a"}, {"key": "a"}], [], "pins"),
    ([HOME] + [{"key": f"p{i}"} for i in range(sp.MAX_STORED)], [], "pins"),
    ([HOME, {"key": "a", "label": "  "}], [], "label"),
    ([HOME, {"key": "a", "group": "Nope"}], ["Daily"], "group"),
    ([{"key": "home", "group": "Daily"}], ["Daily"], "group"),                  # Home never sits under a heading
])
def test_check_prefs_rejects(pins, groups, field):
    with pytest.raises(StoreInvalidInput) as e:
        sp.check_prefs(pins, groups)
    assert e.value.details["field"] == field


def test_check_plant_rules():
    clean, lock = sp.check_plant({"line_owner": ["tickets", "spares"]}, ["tickets"])
    assert clean == {"line_owner": ["tickets", "spares"]} and lock == ["tickets"]
    for defaults, locked in (({"janitor": ["a"]}, []), ({}, ["home"]), ({}, ["a", "b", "c", "d"]),
                             ({"manager": [f"p{i}" for i in range(sp.MAX_PINS + 1)]}, []), ({"manager": ["a", "a"]}, [])):
        with pytest.raises(StoreInvalidInput):
            sp.check_plant(defaults, locked)


# ---- database --------------------------------------------------------------------------------------------

def test_prefs_are_saved_replaced_reset_and_private(engine, tenants):
    t = tenants[0].tenant_id
    me, other = member(engine, t), member(engine, t)
    with tenant_session(engine, t, me) as s:
        assert sp.get_prefs(s) is None
        sp.save_prefs(s, [HOME, {"key": "tickets"}], [])
        sp.save_prefs(s, [HOME, {"key": "spares", "label": "Parts"}], ["Daily"])        # upsert replaces
        assert sp.get_prefs(s) == {"pins": [{"key": "home"}, {"key": "spares", "label": "Parts"}], "groups": ["Daily"]}
        with pytest.raises(StoreInvalidInput):
            sp.save_prefs(s, [{"key": "tickets"}], [])
    with tenant_session(engine, t, other) as s:
        assert sp.get_prefs(s) is None                                                    # someone else's row is not mine
        sp.reset_prefs(s)
    with tenant_session(engine, t, me) as s:
        assert sp.get_prefs(s) is not None
        sp.reset_prefs(s)
        assert sp.get_prefs(s) is None


def test_my_plant_prefers_home_line_then_owned_line_then_first_plant(engine, tenants, a, b):
    t = tenants[0].tenant_id
    me = member(engine, t)
    with tenant_session(engine, t, me) as s:
        none_yet = sp.my_plant(s)
    with a() as s:
        first = plants.create(s, f"Aaa sidebar {uuid.uuid4().hex[:5]}")
        second = plants.create(s, f"Zzz sidebar {uuid.uuid4().hex[:5]}")
        owned_line = lines.create(s, second.id, "Owned")
        home_line = lines.create(s, first.id, "Home")
    with tenant_session(engine, t, me) as s:
        assert sp.my_plant(s) is not None                                                  # the first plant by name
        assert sp.my_plant(s) != second.id
    with engine.begin() as conn:
        conn.execute(text("insert into line_owner (tenant_id, line_id, user_id, role) values (:t, :l, :u, 'owner')"),
                     {"t": t, "l": owned_line.id, "u": me})
    with tenant_session(engine, t, me) as s:
        assert sp.my_plant(s) == second.id
    with engine.begin() as conn:
        conn.execute(text("insert into member_profile (tenant_id, user_id, persona, home_line_id) values (:t, :u, 'engineer', :l)"),
                     {"t": t, "u": me, "l": home_line.id})
    with tenant_session(engine, t, me) as s:
        assert sp.my_plant(s) == first.id
    del none_yet


def test_a_company_without_plants_has_no_plant_sidebar(engine):
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values ('Empty co') returning id")).scalar_one()
    uid = member(engine, tid, "owner")
    with tenant_session(engine, tid, uid) as s:
        assert sp.my_plant(s) is None
        assert sp.get_plant(s, None) == sp.PlantSidebar()


def test_plant_defaults_need_an_admin_and_stay_in_the_company(engine, tenants, a, b):
    t = tenants[0].tenant_id
    plain = member(engine, t)
    with a() as s:
        plant = plants.create(s, f"Sidebar plant {uuid.uuid4().hex[:5]}")
        assert sp.get_plant(s, plant.id) == sp.PlantSidebar(plant.id)
        got = sp.set_plant(s, plant.id, {"manager": ["tickets", "spares"]}, ["tickets"])
        assert got == sp.PlantSidebar(plant.id, {"manager": ["tickets", "spares"]}, ["tickets"])
        sp.set_plant(s, plant.id, {"manager": ["spares"]}, [])                             # upsert
        assert sp.get_plant(s, plant.id) == sp.PlantSidebar(plant.id, {"manager": ["spares"]}, [])
        with pytest.raises(StoreInvalidInput):
            sp.set_plant(s, plant.id, {"nobody": []}, [])
        with pytest.raises(StoreNotFound):
            sp.set_plant(s, uuid.uuid4(), {}, [])
    with tenant_session(engine, t, plain) as s:
        assert sp.get_plant(s, plant.id).defaults == {"manager": ["spares"]}               # members read it
        with pytest.raises(TenantForbidden):
            sp.set_plant(s, plant.id, {}, [])
    with b() as s:
        with pytest.raises(StoreNotFound):
            sp.get_plant(s, plant.id)
        with pytest.raises(StoreNotFound):
            sp.set_plant(s, plant.id, {}, [])
