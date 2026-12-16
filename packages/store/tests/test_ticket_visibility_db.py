"""Brief 220 made the Restricted-ticket policies faster (migration 0220). Who can see what must not have changed:
the ticket, its comments, assignees and followers. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import plants, tenant_session, tickets

CHILDREN = ("ticket_assignee", "ticket_event", "ticket_follower")


@pytest.fixture
def people(engine, tenants):
    """The tenant's owner (an admin) plus three members: the ticket's owner, its assignee and a bystander."""
    ids = {name: uuid.uuid4() for name in ("owner", "assignee", "bystander")}
    with engine.begin() as conn:
        for uid in ids.values():
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                         {"t": tenants[0].tenant_id, "u": uid})
    return {**ids, "admin": tenants[0].user_id}


def _seen(engine, tenant_id, user_id, ticket_id) -> dict[str, int]:
    with tenant_session(engine, tenant_id, user_id) as s:
        out = {"ticket": s.conn.execute(text("select count(*) from ticket where id = :i"), {"i": ticket_id}).scalar_one()}
        for table in CHILDREN:
            out[table] = s.conn.execute(text(f"select count(*) from {table} where ticket_id = :i"),
                                        {"i": ticket_id}).scalar_one()
    return out


@pytest.mark.parametrize("restricted", [True, False])
def test_who_sees_a_ticket_and_its_rows(engine, tenants, a, b, people, restricted):
    with a() as s:
        plant = plants.create(s, f"Visibility {uuid.uuid4().hex[:6]}")
        t = tickets.create(s, plant.id, title="Guard fault", by=(people["admin"], "Admin"),
                           owner=(people["owner"], "Owner"), assignees=[(people["assignee"], "Assignee")],
                           restricted=restricted)
    tid = tenants[0].tenant_id
    everything = _seen(engine, tid, people["admin"], t["id"])
    assert everything["ticket"] == 1 and all(everything[c] >= 1 for c in CHILDREN)
    for who in ("owner", "assignee"):
        assert _seen(engine, tid, people[who], t["id"]) == everything
    nothing = {k: 0 for k in everything}
    assert _seen(engine, tid, people["bystander"], t["id"]) == (nothing if restricted else everything)
    other = tenants[1]
    assert _seen(engine, other.tenant_id, other.user_id, t["id"]) == nothing
