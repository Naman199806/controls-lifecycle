"""Brief 377 on a real Postgres: one identity per connection, changes of connections that are on, unseen across
tenants. Synthetic data."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import source_identity as repo
from store import tenant_session
from store.errors import StoreNotFound

T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


def _company(engine):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Sample 377') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
        pid = conn.execute(text("insert into plant (tenant_id, name) values (:t, 'Sample plant') returning id"),
                           {"t": tid}).scalar_one()
        lid = conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'Line 1') returning id"),
                           {"t": tid, "p": pid}).scalar_one()
        cid = uuid.uuid4()
        conn.execute(text("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status) "
                          "values (:c, :t, :l, 'opcua', 'Sample PLC', 'on')"), {"c": cid, "t": tid, "l": lid})
    return tid, uid, cid


def test_saved_read_back_listed_when_changed_and_private(engine):
    tid, uid, cid = _company(engine)
    other_tid, other_uid, _ = _company(engine)
    first = repo.Identity(cid, {"serial": "SAMPLE-1", "nodes": ["g/n"]}, T0, T0)
    with tenant_session(engine, tid, uid) as s:
        assert repo.get(s, cid) is None
        repo.save(s, first)
        assert repo.get(s, cid) == first and repo.changed_since(s, T0 - timedelta(days=1)) == []
        later = T0 + timedelta(hours=1)
        changed = repo.Identity(cid, {"serial": "SAMPLE-2"}, later, later, first.identity, later, "another_device")
        repo.save(s, changed)
        got = repo.changed_since(s, T0)
        assert [x.record for x in got] == [changed]
        assert (got[0].line_name, got[0].endpoint_label) == ("Line 1", "Sample PLC")
        assert repo.changed_since(s, later + timedelta(seconds=1)) == []
    with tenant_session(engine, other_tid, other_uid) as s:
        assert repo.changed_since(s, T0) == []
        with pytest.raises(StoreNotFound):
            repo.get(s, cid)
        with pytest.raises(StoreNotFound):
            repo.save(s, first)
