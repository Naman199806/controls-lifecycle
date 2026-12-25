"""The seeded people of the real-stack journeys (brief 271): one per department, plain members, idempotent."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import people  # noqa: E402


def test_one_person_per_department_with_their_own_address():
    from store import org, personas, routing

    assert [p.department for p in people.ROSTER] == [k for k, _ in org.DEPARTMENTS]   # docs/departments.md, in order
    assert len({p.email for p in people.ROSTER}) == len(people.ROSTER)
    assert len({p.user_id for p in people.ROSTER}) == len(people.ROSTER)
    assert all(p.email.endswith("@lakeside-bottling.example") for p in people.ROSTER)      # synthetic, never a mailbox
    assert all(p.persona in personas.PERSONAS and p.level in org.LEVELS for p in people.ROSTER)
    teams = set(routing.DEFAULT_TEAMS) | {"Plant leadership", "Continuous improvement", "NPI"}   # defaults + 227's own teams
    assert {p.team for p in people.ROSTER} <= teams


def test_ids_are_stable_between_runs():
    assert people.BY_DEPARTMENT["quality"].user_id == people.Person("quality", "x", "quality", "Quality", "x").user_id


def test_the_department_teams_are_the_ones_227_creates():
    from store import department_work

    assert {k.team for k in department_work.KINDS.values()} <= {p.team for p in people.ROSTER} | {"Engineering"}


@pytest.fixture(scope="module")
def seeded():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    import stack
    from fresh_db import fresh_database

    with fresh_database(url, "stack_people") as db:
        stack.migrate(db)
        stack.seed(db)
        yield db


def test_everyone_is_a_member_of_their_department_and_team_not_an_admin(seeded):
    import seed_demo
    import stack
    from store import access, make_engine, permissions, personas, routing, tenant_session

    engine = make_engine(stack._sqlalchemy_url(seeded))
    try:
        for p in people.ROSTER:
            with tenant_session(engine, seed_demo.DEMO_TENANT_ID, p.user_id) as s:
                ctx = permissions.context(s)
                facts = access.facts(s)
                assert not ctx.tenant_admin, p.department
                assert ctx.role == permissions.role_for_job(people.JOB_OF[p.persona]), p.department
                assert facts.department == p.department and facts.level == p.level
                assert personas.get_profile(s).persona == p.persona
                mine = {t["name"] for t in routing.config(s, _plant(s))["teams"] if any(str(m["user_id"]) == str(p.user_id) for m in t["members"])}
                assert mine == {p.team}, p.department
    finally:
        engine.dispose()


def test_seeding_twice_changes_nothing(seeded):
    import stack
    from sqlalchemy import text
    from store import make_engine

    engine = make_engine(stack._sqlalchemy_url(seeded))
    try:
        def counts():
            with engine.connect() as c:
                return [c.execute(text(f"select count(*) from {t}")).scalar()
                        for t in ("tenant_member", "org_position", "team_member", "member_profile", "line_owner", "team")]
        before = counts()
    finally:
        engine.dispose()
    stack.seed(seeded)
    engine = make_engine(stack._sqlalchemy_url(seeded))
    try:
        assert counts() == before
    finally:
        engine.dispose()


def _plant(s):
    from store import plants
    return plants.list(s).items[0].id


def test_newcomers_have_a_sign_in_and_nothing_else(seeded):
    """Brief 325: the first day starts with no company."""
    import stack
    from sqlalchemy import text
    from store import make_engine

    engine = make_engine(stack._sqlalchemy_url(seeded))
    try:
        with engine.connect() as c:
            for n in people.NEWCOMERS:
                assert c.execute(text("select count(*) from auth.users where id = :u"), {"u": n.user_id}).scalar() == 1
                assert c.execute(text("select count(*) from tenant_member where user_id = :u"), {"u": n.user_id}).scalar() == 0
    finally:
        engine.dispose()
