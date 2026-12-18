"""Coverage for store.org database functions: chart writes, history, import, claim, 403/404/422, cross-tenant."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import lines, machines, org, plants, tenant_session
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenants import TenantForbidden


def _user(engine, tenant, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenant.tenant_id, "u": uid, "r": role})
    return uid


def _tag():
    return uuid.uuid4().hex[:6]


def test_departments_and_set_department(a, b):
    with a() as s:
        p = plants.create(s, f"OrgP {_tag()}")
        assert [d.key for d in org.departments(s)][:8] == list(org.DEPARTMENT_KEYS)
        d = org.set_department(s, "quality", name="QA Team", hidden=True)
        assert d.name == "QA Team" and d.hidden
        d2 = org.set_department(s, "quality", hidden=False)
        assert not d2.hidden and d2.name == "QA Team"
        local = org.set_department(s, "quality", name="Plant QA", plant_id=str(p.id))
        assert local.scope == "plant" and local.plant_id == str(p.id)
        assert any(x.scope == "plant" for x in org.departments(s))
        with pytest.raises(StoreNotFound):
            org.set_department(s, "nope")
        with pytest.raises(StoreInvalidInput):
            org.set_department(s, "quality", name="   ")
        with pytest.raises(StoreNotFound):
            org.set_department(s, "quality", plant_id=str(uuid.uuid4()))
    with b() as s:
        assert [d.name for d in org.departments(s) if d.key == "quality" and d.scope == "company"] == ["Quality"]
        with pytest.raises(StoreNotFound):
            org.set_department(s, "quality", plant_id=str(p.id))


def test_positions_move_history_and_delete(engine, tenants, a, b):
    ua, ub = _user(engine, tenants[0]), _user(engine, tenants[0])
    with a() as s:
        boss = org.create_position(s, title=f"Boss {_tag()}", level="director", department="plant_leadership", user_id=str(ua))
        sub = org.create_position(s, title="Sub", level="lead", department="maintenance", reports_to_position_id=boss,
                                  user_id=str(ub), name="Bee")
        vacant = org.create_position(s, title="Vacant seat", reports_to_position_id=sub)
        o = org.load(s)
        assert o.manager_of(str(ub)) == str(ua) and o.can_see(str(ua), str(ub))
        assert org.subtree(s, str(ua)) == [str(ub)] and org.manager_of(s, str(ub)) == str(ua)
        assert org.can_see(s, str(ub), str(ua)) is False
        assert org.department_of(s, str(ub)).key == "maintenance"
        assert org.owned_by(s, str(ub)) == [] and org.owners_of(s, "line", str(uuid.uuid4())) == []
        wrapped = org.Org(s)
        assert wrapped.manager_of(str(ub)) == str(ua)
        with pytest.raises(AttributeError):
            wrapped._private
        # a loop is refused
        with pytest.raises(Exception):
            org.move(s, boss, sub)
        org.move(s, vacant, boss)
        org.move(s, vacant, None)
        # update: new title, vacate, and take a seat (the old seat of that person becomes vacant)
        org.update_position(s, sub, {"title": "Sub lead", "level": "manager", "department": "quality"})
        org.update_position(s, vacant, {"user_id": str(ub)})
        pos = {p.id: p for p in org.load(s).positions}
        assert pos[sub].person_id is None and pos[vacant].person_id == str(ub)
        org.update_position(s, vacant, {"vacate": True})
        org.update_position(s, sub, {"email": f"new{_tag()}@example.com", "name": "Newbie"})
        assert len(org.history(s, ub)) >= 2 and org.history(s, ub, limit=1)[0]["title"]
        org.delete_position(s, vacant)
        with pytest.raises(StoreNotFound):
            org.delete_position(s, vacant)
        with pytest.raises(StoreNotFound):
            org.update_position(s, str(uuid.uuid4()), {"title": "x"})
        with pytest.raises(StoreInvalidInput):
            org.update_position(s, sub, {"level": "emperor"})
        with pytest.raises(StoreInvalidInput):
            org.create_position(s, title="", level="lead")
        with pytest.raises(StoreNotFound):
            org.create_position(s, title="x", reports_to_position_id=str(uuid.uuid4()))
        with pytest.raises(StoreNotFound):
            org.create_position(s, title="x", plant_id=str(uuid.uuid4()))
        with pytest.raises(StoreNotFound):
            org.create_position(s, title="x", user_id=str(uuid.uuid4()))
        with pytest.raises(StoreNotFound):
            org.create_position(s, title="x", department=str(uuid.uuid4()))
    with b() as s:                                                    # tenant B sees none of it
        assert org.load(s).positions == [] or all(p.id not in {boss, sub} for p in org.load(s).positions)
        with pytest.raises(StoreNotFound):
            org.update_position(s, boss, {"title": "hijack"})
        with pytest.raises(StoreNotFound):
            org.create_position(s, title="x", reports_to_position_id=boss)
        assert org.history(s, ua) == []


def test_non_admin_cannot_write_the_chart(engine, tenants, a):
    m = _user(engine, tenants[0])
    with tenant_session(engine, tenants[0].tenant_id, m) as s:
        for call in (lambda: org.create_position(s, title="x"), lambda: org.move(s, str(uuid.uuid4()), None),
                     lambda: org.delete_position(s, str(uuid.uuid4())), lambda: org.set_dotted(s, str(uuid.uuid4()), []),
                     lambda: org.set_ownership(s, str(uuid.uuid4()), []), lambda: org.set_department(s, "quality"),
                     lambda: org.apply_import(s, []), lambda: org.update_position(s, str(uuid.uuid4()), {})):
            with pytest.raises(TenantForbidden):
                call()
        assert len(org.departments(s)) >= 8                           # reading is fine


def test_dotted_and_ownership_links(engine, tenants, a, b):
    with a() as s:
        p = plants.create(s, f"OrgL {_tag()}")
        ln = lines.create(s, p.id, "Line 1")
        m = machines.create(s, ln.id, "Press")
        pos = org.create_position(s, title=f"Owner {_tag()}")
        org.set_ownership(s, pos, [("line", str(ln.id)), ("machine", str(m.id)), ("line", str(ln.id)),
                                   ("area", "Paint shop"), ("department", "quality")])
        org.set_dotted(s, pos, [("line", str(ln.id)), ("area", "Dock")])
        o = org.load(s)
        assert {(x.kind, x.target_id) for x in o.ownerships if x.position_id == pos} >= {("line", str(ln.id)), ("area", "Paint shop")}
        assert {x.target_kind for x in o.dotted if x.position_id == pos} == {"line", "area"}
        d = org.directory(s)
        assert set(d) == {"plants", "lines", "machines", "projects", "teams", "members"}
        assert str(ln.id) in {x["id"] for x in d["lines"]}
        with pytest.raises(StoreInvalidInput):
            org.set_ownership(s, pos, [("galaxy", "x")])
        with pytest.raises(StoreInvalidInput):
            org.set_dotted(s, pos, [("machine", str(m.id))])
        with pytest.raises(StoreInvalidInput):
            org.set_ownership(s, pos, [("area", "")])
        with pytest.raises(StoreInvalidInput):
            org.set_ownership(s, pos, [("area", f"a{i}") for i in range(org.MAX_LINKS + 1)])
        with pytest.raises(StoreNotFound):
            org.set_ownership(s, pos, [("line", "not-a-uuid")])
        with pytest.raises(StoreNotFound):
            org.set_ownership(s, pos, [("line", str(uuid.uuid4()))])
        with pytest.raises(StoreNotFound):
            org.set_ownership(s, str(uuid.uuid4()), [])
    with b() as s:
        assert str(ln.id) not in {x["id"] for x in org.directory(s)["lines"]}
        with pytest.raises(StoreNotFound):
            org.set_ownership(s, pos, [])
        pb = org.create_position(s, title="B owner")
        with pytest.raises(StoreNotFound):
            org.set_ownership(s, pb, [("line", str(ln.id))])           # tenant A's line is invisible


def test_upsert_person_and_claim(engine, tenants, a, b, svc):
    email = f"claim{_tag()}@example.com"
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            org.upsert_person(s)
        pid = org.upsert_person(s, email=f" {email.upper()} ", name="Cla Im")
        assert org.upsert_person(s, email=email, name="Renamed") == pid
        uid = _user(engine, tenants[0])
        assert org.upsert_person(s, user_id=str(uid)) == str(uid)
        assert org.upsert_person(s, user_id=str(uid), name="Joined") == str(uid)
        with pytest.raises(StoreNotFound):
            org.upsert_person(s, user_id=str(uuid.uuid4()))
    claimer = _user(engine, tenants[0])
    with svc() as ss:
        assert org.claim(ss, tenants[0].tenant_id, claimer, "  ") is False
        assert org.claim(ss, tenants[1].tenant_id, claimer, email) is False      # other tenant: not a match
        assert org.claim(ss, tenants[0].tenant_id, claimer, email) is True
        assert org.claim(ss, tenants[0].tenant_id, claimer, email) is False      # already joined
    with a() as s:
        assert org.load(s).people[str(claimer)].joined is True
    with b() as s:
        assert str(claimer) not in org.load(s).people


def test_apply_import_all_or_nothing(engine, tenants, a, b):
    t = _tag()
    boss, rep = f"boss{t}@example.com", f"rep{t}@example.com"
    items = [{"email": rep, "title": "Tech", "department": "maintenance", "manager_email": boss, "name": "Rep"},
             {"email": boss, "title": "Head", "dotted": []}]
    with a() as s:
        assert org.apply_import(s, items) == {"created": 2, "updated": 0}
        again = org.apply_import(s, [{**items[0], "title": "Senior tech", "level": "lead"}, items[1]])
        assert again == {"created": 0, "updated": 2}
        with pytest.raises(StoreInvalidInput):                         # unknown manager
            org.apply_import(s, [{"email": f"x{t}@example.com", "title": "X", "manager_email": f"nobody{t}@example.com"}])
    with a() as s:
        with pytest.raises(StoreInvalidInput):                         # a loop
            org.apply_import(s, [{"email": boss, "title": "Head", "manager_email": rep},
                                 {"email": rep, "title": "Tech", "manager_email": boss}])
    with b() as s:
        assert org.apply_import(s, []) == {"created": 0, "updated": 0}
        assert not [p for p in org.load(s).people.values() if p.email in (boss, rep)]
