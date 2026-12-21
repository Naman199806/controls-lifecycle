"""Brief 309 end to end: a machine made and filled in through the real store, read back as one card per role, through
the real app (main.create_app registers the route) on a real Postgres. Skips without STORE_TEST_DATABASE_URL."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine
    from tests.load.localdb import migrate, sqlalchemy_url

    migrate(url)
    eng = make_engine(sqlalchemy_url(url))
    yield eng
    eng.dispose()


def test_an_operator_and_an_owner_get_their_own_card(engine, monkeypatch):
    from fastapi.testclient import TestClient

    from api.core.auth import Authenticator, Principal, get_authenticator
    from api.core.settings import get_settings
    from api.main import create_app
    from store import lines, machine_record, machines, plants, tenant_session

    owner, operator = str(uuid.uuid4()), str(uuid.uuid4())
    with engine.begin() as conn:
        for u in (owner, operator):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
        tenant = str(conn.execute(text("insert into tenant (name) values ('Card e2e') returning id")).scalar_one())
        for u, role in ((owner, "owner"), (operator, "member")):
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tenant, "u": u, "r": role})
    with tenant_session(engine, tenant, owner) as s:
        line = lines.create(s, plants.create(s, "Sample plant").id, "Sample line")
        machine = machines.create(s, line.id, "Sample capper", criticality=2)
        machine_record.update(s, machine.id, {"vendor": "Sample OEM", "serial_number": "SN-1"})
        s.conn.execute(text("insert into line_member (id, tenant_id, line_id, user_id, role, display_name) "
                            "values (gen_random_uuid(), :t, :l, :u, 'operator', 'Sample operator')"),
                       {"t": tenant, "l": line.id, "u": operator})

    who = {"user": owner}

    class SignedIn(Authenticator):
        def __init__(self):
            pass

        def authenticate(self, request):
            return Principal("user", who["user"], tenant, frozenset({"plant:read"}))

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    get_settings.cache_clear()
    app = create_app()
    app.dependency_overrides[get_authenticator] = SignedIn
    client = TestClient(app)
    try:
        full = client.get(f"/machines/{machine.id}/summary?for=card")
        assert full.status_code == 200, full.text
        assert full.json()["role"] == "engineer" and "maintenance" in full.json()["sections"]
        assert full.json()["sections"]["identity"]["serial_number"] == "SN-1"
        who["user"] = operator
        trimmed = client.get(f"/machines/{machine.id}/summary?for=card").json()
        assert trimmed["role"] == "operator"
        assert set(trimmed["sections"]) == {"identity", "live", "stop", "what_to_do"}
    finally:
        get_settings.cache_clear()
