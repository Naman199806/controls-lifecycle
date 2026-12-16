"""E2E (brief 235): a comment and its file are in the very next GET of the ticket.

Real Postgres with row-level security, one transaction per request (skips without STORE_TEST_DATABASE_URL; use a fresh
database for this module). Synthetic data only.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_a_posted_comment_and_file_are_in_the_next_get(engine, monkeypatch, tmp_path):
    from jobqueue import LocalDocumentStore, configure_documents
    from store import plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import ticket_files, tickets

    configure_documents(LocalDocumentStore(tmp_path / "docs"))
    user = str(uuid.uuid4())
    with engine.begin() as conn:
        tenant = str(conn.execute(text("insert into tenant (name) values ('E2E comment round trip') returning id")).scalar_one())
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": user})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": tenant, "u": user})
    with tenant_session(engine, tenant, user) as s:
        plant = str(plants.create(s, "Plant 1").id)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    client, who = make_client(tickets.router, ticket_files.router)
    who.current = principal(tenant=tenant, user=user, scopes=frozenset({"plant:read", "plant:write"}))
    try:
        made = client.post(f"/plants/{plant}/tickets", json={"title": "Drive belt", "your_name": "Maria", "owner": {"user_id": user, "name": "Maria"}, "auto_route": False})
        assert made.status_code == 201, made.text
        url = f"/tickets/{made.json()['id']}"

        posted = client.post(f"{url}/comments", json={"your_name": "Maria", "text": "Checked the drive belt"})
        assert posted.status_code == 201, posted.text
        got = client.get(url).json()
        assert [e["body"] for e in got["events"] if e["kind"] == "comment"] == ["Checked the drive belt"]
        assert got["comment_count"] == 1 and got["updated_at"] == posted.json()["updated_at"]

        up = client.post(f"{url}/files", params={"name": "oil.txt", "your_name": "Maria", "upload_id": "round-trip-0001"},
                         content=b"oil on the housing, synthetic", headers={"content-type": "text/plain"})
        assert up.status_code == 201, up.text
        file_id = up.json()["attachments"][0]["id"]
        assert client.post(f"{url}/comments", json={"your_name": "Maria", "text": "Photo of the leak", "attachment_ids": [file_id]}).status_code == 201
        got = client.get(url).json()
        last = [e for e in got["events"] if e["kind"] == "comment"][-1]
        assert last["body"] == "Photo of the leak" and last["attachment_ids"] == [file_id]
        assert [(a["name"], a["event_id"]) for a in got["attachments"]] == [("oil.txt", last["id"])]
    finally:
        configure_documents(None)
