"""E2E (brief 232): the Me hub's summary on real Postgres with row-level security, over the real org, goals, tickets,
downtime, skills matrix, 1:1 notes and contribution record.

The person sees only their own day; their record is the one their manager sees; with the record turned off the summary
says so. Skips without STORE_TEST_DATABASE_URL.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from test_contribution import _seed, engine  # noqa: F401  (the same plant and the same fixture)


def _more(engine, ids):
    new = lambda: str(uuid.uuid4())  # noqa: E731
    now = datetime.now(timezone.utc)
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        t, me = ids["tenant"], ids["tech"]
        x("insert into ticket (id, tenant_id, plant_id, number, title, kind, status, owner_id, owner_name, line_id, "
          "due_on, created_by_name) values (:i, :t, :p, 2001, 'Grease the capper', 'work_order', 'todo', :o, 'Tess', "
          ":l, :d, 'Tess')", i=new(), t=t, p=ids["plant"], o=me, l=ids["line"], d=now.date() - timedelta(days=1))
        x("insert into downtime_event (id, tenant_id, line_id, natural_key, started_at, ended_at) values (:i, :t, :l, "
          "'stop-1', :a, :b)", i=new(), t=t, l=ids["line"], a=now - timedelta(hours=3), b=now - timedelta(hours=2))
        x("insert into one_on_one (tenant_id, leader_id, report_id, notes, notes_by) values (:t, :l, :r, "
          "'Talk about PMs', :l)", t=t, l=ids["mgr"], r=me)


def test_me_hub_end_to_end(engine, monkeypatch):  # noqa: F811
    from v3_harness import make_client, principal

    from api.routes import contribution, me

    ids = {k: str(uuid.uuid4()) for k in ("tenant", "boss", "mgr", "peer", "tech", "plant", "line", "project", "pm",
                                          "secret", "idea", "ppap")}
    _seed(engine, ids)
    _more(engine, ids)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    records, rec_who = make_client(contribution.router)
    mine, who = make_client(me.router)

    def summary(name):
        who.current = principal(tenant=ids["tenant"], user=ids[name])
        got = mine.get("/me/summary")
        assert got.status_code == 200, got.text
        return got.json()

    def as_(name):
        rec_who.current = principal(tenant=ids["tenant"], user=ids[name])
        return records

    off = summary("tech")
    assert off["wins"] == {"off": True, "items": []}
    today = {r["key"]: r["count"] for r in off["today"]}
    assert today["tickets"] == 1 and today["stops"] == 1
    assert off["one_on_one"]["manager"] == "Morgan Manager" and off["one_on_one"]["notes"] == "Talk about PMs"
    assert off["setup"], "the welcome steps are not done yet"

    assert as_("boss").put("/contribution/settings", json={"mode": "chain"}).status_code == 200
    on = summary("tech")
    assert on["wins"]["off"] is False

    peer = summary("peer")                                             # only my own day
    assert {r["count"] for r in peer["today"]} == {0} and peer["skills"] is None
    assert "Grease the capper" not in str(peer)

    url = f"/contribution/people/{ids['tech']}"
    own, theirs = as_("tech").get(url).json(), as_("mgr").get(url).json()
    own.pop("may"), theirs.pop("may")
    assert own == theirs
