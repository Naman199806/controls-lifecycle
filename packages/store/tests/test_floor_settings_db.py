"""store.floor_settings (brief 319): own row under RLS, partial changes, and the pure checks."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import floor_settings as fs, tenant_session
from store.errors import StoreInvalidInput


@pytest.mark.parametrize("changes", [{}, {"locale": None}, {"locale": "fr"}, {"glove": 1}, {"size": "large"}])
def test_bad_or_empty_changes_are_refused(changes):
    with pytest.raises(StoreInvalidInput):
        fs.check_changes(changes)


def test_save_changes_only_what_is_given(engine, tenants):
    tenant, uid = tenants[0].tenant_id, uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenant, "u": uid})
    with tenant_session(engine, tenant, uid) as s:
        assert fs.get(s) == fs.FloorSettings()
        fs.save(s, {"glove": True})
        assert fs.save(s, {"locale": "es"}) == fs.FloorSettings("es", True, None, "en")
