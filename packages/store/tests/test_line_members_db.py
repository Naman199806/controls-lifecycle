"""Line members (brief 128) against a real Postgres with RLS: roles, contractor end dates, the tenant setting,
and who reads line main. Skipped without a DB. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from store import lines, machines, plants, tenant_session
from store import line_hub as hub
from store import line_members as lm
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenant_admin import TenantForbidden

GUIDE = "1. Check the starwheel for a jammed cap.\n2. Clear it.\n3. Reset E21 on the HMI."


@pytest.fixture
def crew(engine, tenants):
    """Tenant A's owner plus: an admin, two plain members (eng, tech) and a contractor-to-be (con)."""
    t = tenants[0]
    ids = {"owner": t.user_id}
    with engine.begin() as conn:
        for name, role in (("admin", "admin"), ("eng", "member"), ("tech", "member"), ("con", "viewer")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t.tenant_id, "u": uid, "r": role})
            ids[name] = uid
    return {k: (lambda u=u: tenant_session(engine, t.tenant_id, u)) for k, u in ids.items()}, ids


@pytest.fixture(autouse=True)
def access_on(engine, tenants):
    """Every test starts from the default: the tenant setting row absent (everyone reads every line)."""
    with engine.begin() as conn:
        conn.execute(text("delete from tenant_line_access where tenant_id = :t"), {"t": tenants[0].tenant_id})
    yield


def a_line_with_main(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Members plant {tag}")
    ln = lines.create(s, p.id, f"Capper line {tag}")
    m = machines.create(s, ln.id, "Capper 1")
    return ln, m


def released(engine, tenants, s, ln, machine=None, title="Capper jam E21"):
    """Release one line main item inside the caller's session, returning its library item id."""
    iid, rid = uuid.uuid4(), uuid.uuid4()
    t = tenants[0].tenant_id
    conn = s.conn
    if conn is not None:
        conn.execute(text("""insert into library_item (id, tenant_id, scope, scope_id, line_id, machine_id, kind, title, tags)
                             values (:i, :t, :sc, :sid, :l, :m, 'procedure', :ti, array['hub:troubleshooting'])"""),
                     {"i": iid, "t": t, "sc": "machine" if machine else "line", "sid": machine.id if machine else ln.id,
                      "l": ln.id, "m": machine.id if machine else None, "ti": title})
        conn.execute(text("""insert into library_revision (id, tenant_id, item_id, label, body, status, approver_name, released_at)
                             values (:r, :t, :i, 'A', cast(:b as jsonb), 'released', 'Olga Owner', now())"""),
                     {"r": rid, "t": t, "i": iid, "b": '{"text": "%s"}' % GUIDE.replace("\n", "\\n")})
        conn.execute(text("update library_item set current_revision_id = :r where id = :i"), {"r": rid, "i": iid})
    return iid


def count_main(s, ln):
    return len(hub.line_main(s, ln.id).items)


# ---- roles and who may manage ---------------------------------------------------------------------

def test_roles_are_the_six_named_ones():
    assert lm.ROLES == ("owner", "engineer", "maintenance", "operator", "viewer", "contractor")


def test_admin_adds_members_with_roles_and_lists_them(crew):
    as_, ids = crew
    with as_["admin"]() as s:
        ln, _ = a_line_with_main(s)
        e = lm.add(s, ln.id, ids["eng"], "engineer", "Erin Engineer")
        lm.add(s, ln.id, ids["tech"], "maintenance", "Tom Tech")
        got = lm.list_for_line(s, ln.id)
        assert [(x.display_name, x.role) for x in got] == [("Erin Engineer", "engineer"), ("Tom Tech", "maintenance")]
        assert e.until is None and e.active
        with pytest.raises(StoreInvalidInput):
            lm.add(s, ln.id, ids["eng"], "engineer", "Erin again")          # one row per person per line
        with pytest.raises(StoreInvalidInput):
            lm.add(s, ln.id, ids["tech"], "captain", "Bad role")


def test_a_plain_member_cannot_add_but_a_line_owner_can(crew):
    as_, ids = crew
    with as_["admin"]() as s:
        ln, _ = a_line_with_main(s)
        lm.add(s, ln.id, ids["eng"], "owner", "Erin Owner")
    with as_["tech"]() as s:
        with pytest.raises(TenantForbidden):
            lm.add(s, ln.id, ids["tech"], "owner", "Self promote")
    with as_["eng"]() as s:
        lm.add(s, ln.id, ids["tech"], "maintenance", "Tom Tech")           # the line's own owner manages it
        assert len(lm.list_for_line(s, ln.id)) == 2


def test_contractor_needs_a_future_or_today_end_date(crew):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        with pytest.raises(StoreInvalidInput):
            lm.add(s, ln.id, ids["con"], "contractor", "Cory Contractor")
        with pytest.raises(StoreInvalidInput):
            lm.add(s, ln.id, ids["con"], "contractor", "Cory Contractor", until=lm.today(s) - timedelta(days=1))
        c = lm.add(s, ln.id, ids["con"], "contractor", "Cory Contractor", until=lm.today(s) + timedelta(days=30))
        assert c.until == lm.today(s) + timedelta(days=30) and c.active and not c.expired


def test_update_and_remove(crew):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        m = lm.add(s, ln.id, ids["eng"], "viewer", "Erin")
        m2 = lm.update(s, m.id, role="engineer")
        assert m2.role == "engineer"
        lm.remove(s, m.id)
        assert lm.list_for_line(s, ln.id) == []
        with pytest.raises(StoreNotFound):
            lm.remove(s, m.id)


def test_member_must_belong_to_the_company(crew, engine):
    as_, ids = crew
    stranger = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": stranger})
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        with pytest.raises(StoreInvalidInput):
            lm.add(s, ln.id, stranger, "viewer", "Stranger")


# ---- line main access: the setting ----------------------------------------------------------------

def test_default_everyone_reads_every_line(crew, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        released(engine, tenants, s, ln)
        assert lm.get_access(s).everyone_reads_every_line is True
    with as_["tech"]() as s:
        assert count_main(s, ln) == 1
        assert lm.can_read_line(s, ln.id) is True


def test_turning_it_off_limits_line_main_to_members_and_admins(crew, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        released(engine, tenants, s, ln)
        lm.add(s, ln.id, ids["eng"], "engineer", "Erin")
        assert lm.set_access(s, False).everyone_reads_every_line is False
    with as_["tech"]() as s:                       # not on the line
        assert count_main(s, ln) == 0
        assert lm.can_read_line(s, ln.id) is False
    with as_["eng"]() as s:                        # on the line
        assert count_main(s, ln) == 1
    with as_["admin"]() as s:                      # owners and admins always read
        assert count_main(s, ln) == 1
    with as_["owner"]() as s:
        lm.set_access(s, True)
    with as_["tech"]() as s:
        assert count_main(s, ln) == 1


def test_only_an_admin_changes_the_setting(crew):
    as_, ids = crew
    with as_["eng"]() as s:
        with pytest.raises(TenantForbidden):
            lm.set_access(s, False)


# ---- contractors lose access after their end date -------------------------------------------------

def test_contractor_reads_until_the_end_date_then_cannot_even_with_the_setting_on(crew, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        released(engine, tenants, s, ln)
        c = lm.add(s, ln.id, ids["con"], "contractor", "Cory Contractor", until=lm.today(s))
    with as_["con"]() as s:
        assert count_main(s, ln) == 1               # the end date itself is still inside the contract
    with engine.begin() as conn:                    # a day passes: the end date is now yesterday
        conn.execute(text("update line_member set until = current_date - 1 where id = :i"), {"i": c.id})
    with as_["con"]() as s:
        assert count_main(s, ln) == 0
        assert lm.can_read_line(s, ln.id) is False
    with as_["owner"]() as s:
        got = lm.list_for_line(s, ln.id)
        assert got[0].expired and not got[0].active   # still listed, so an owner sees who lapsed
        lm.update(s, c.id, until=lm.today(s) + timedelta(days=7))      # extending restores access
    with as_["con"]() as s:
        assert count_main(s, ln) == 1


def test_contractor_with_setting_off_sees_only_their_line(crew, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln1, _ = a_line_with_main(s)
        ln2, _ = a_line_with_main(s)
        released(engine, tenants, s, ln1)
        released(engine, tenants, s, ln2)
        lm.add(s, ln1.id, ids["con"], "contractor", "Cory", until=lm.today(s) + timedelta(days=5))
        lm.set_access(s, False)
    with as_["con"]() as s:
        assert count_main(s, ln1) == 1
        assert count_main(s, ln2) == 0
    with as_["owner"]() as s:
        lm.set_access(s, True)


def test_expiring_soon_lists_contractors_ending_within_days(crew):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        lm.add(s, ln.id, ids["con"], "contractor", "Cory", until=lm.today(s) + timedelta(days=3))
        lm.add(s, ln.id, ids["eng"], "engineer", "Erin")
        soon = lm.expiring(s, ln.id, within_days=7)
        assert [x.display_name for x in soon] == ["Cory"]
        assert lm.expiring(s, ln.id, within_days=1) == []


# ---- RLS: tenants, revisions, writes ---------------------------------------------------------------

def test_other_tenant_sees_no_members_and_no_setting(crew, b, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        lm.add(s, ln.id, ids["eng"], "engineer", "Erin")
        lm.set_access(s, False)
    with b() as s:
        with pytest.raises(StoreNotFound):
            lm.list_for_line(s, ln.id)
        assert lm.get_access(s).everyone_reads_every_line is True       # B's own default, not A's
    with as_["owner"]() as s:
        lm.set_access(s, True)


def test_revisions_follow_the_item_rule(crew, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, _ = a_line_with_main(s)
        iid = released(engine, tenants, s, ln)
        lm.set_access(s, False)
    with as_["tech"]() as s:
        assert s.conn.execute(text("select count(*) from library_revision where item_id = :i"), {"i": iid}).scalar() == 0
    with as_["admin"]() as s:
        assert s.conn.execute(text("select count(*) from library_revision where item_id = :i"), {"i": iid}).scalar() == 1
    with as_["owner"]() as s:
        lm.set_access(s, True)


def test_line_main_for_a_machine_includes_line_wide_items(crew, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, m = a_line_with_main(s)
        other = machines.create(s, ln.id, "Capper 2")
        released(engine, tenants, s, ln, title="Line wide")
        released(engine, tenants, s, ln, machine=m, title="Capper 1 only")
        released(engine, tenants, s, ln, machine=other, title="Capper 2 only")
        got = lm.main_for_machine(s, m.id)
        assert [x.title for x in got] == ["Capper 1 only", "Line wide"]      # the machine's own first
        with pytest.raises(StoreNotFound):
            lm.main_for_machine(s, uuid.uuid4())


# ---- what the floor card and the bots read: answer sources for one machine ---------------------------

def test_card_sources_put_line_main_first_then_only_my_own_drafts(crew, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, m = a_line_with_main(s)
        released(engine, tenants, s, ln, machine=m, title="Capper 1 only")
        released(engine, tenants, s, ln, title="Line wide")
        hub.create_item(s, hub.WorkItemIn(kind="troubleshooting", title="Owner draft", body="my idea", line_id=ln.id))
    with as_["eng"]() as s:
        hub.create_item(s, hub.WorkItemIn(kind="troubleshooting", title="Erin draft", body="erin idea", line_id=ln.id,
                                          visibility="shared", shared_with=[ids["owner"]]))
    with as_["owner"]() as s:
        got = lm.card_sources(s, m.id)
    assert [(x.label, x.title) for x in got] == [("line main", "Capper 1 only"), ("line main", "Line wide"),
                                                  ("draft", "Owner draft")]     # Erin's shared draft is never used
    with as_["tech"]() as s:
        assert [x.label for x in lm.card_sources(s, m.id)] == ["line main", "line main"]


def test_card_sources_follow_line_access(crew, engine, tenants):
    as_, ids = crew
    with as_["owner"]() as s:
        ln, m = a_line_with_main(s)
        released(engine, tenants, s, ln)
        lm.set_access(s, False)
    with as_["tech"]() as s:
        assert lm.card_sources(s, m.id) == []
    with as_["owner"]() as s:
        lm.set_access(s, True)
