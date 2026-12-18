"""E2E (brief 258): one calm inbox. A person marks items done and snoozes one, over the real API on real Postgres with
row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module). They see their choices again
from a "second device" (a new request), a colleague and a second company see none of it, and an ended snooze is gone.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "services" / "api" / "tests"))

UTC = timezone.utc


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
        if raw.execute("select to_regclass('public.inbox_item_state')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0245_inbox_item_state.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture()
def world(engine, monkeypatch):
    from contextlib import contextmanager

    from store import tenant_session
    from test_permissions_routes import auth, make_app

    from api.routes import notifications as routes

    ids = {k: str(uuid.uuid4()) for k in ("ta", "tb", "me", "mate", "other")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t in ("ta", "tb"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[t], n=f"Inbox {t}")
        for u, t in (("me", "ta"), ("mate", "ta"), ("other", "tb")):
            x("insert into auth.users (id) values (:u)", u=ids[u])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')", t=ids[t], u=ids[u])

    @contextmanager
    def db(principal):
        with tenant_session(engine, principal.tenant_id, principal.user_id) as s:
            yield s

    monkeypatch.setattr(routes, "tenant_db", db)
    from fastapi.testclient import TestClient

    client = TestClient(make_app(routes.router), raise_server_exceptions=False)
    headers = {u: auth(ids[u], ids["tb" if u == "other" else "ta"]) for u in ("me", "mate", "other")}
    return client, headers, ids, engine


def iso(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).isoformat()


def test_done_and_snooze_follow_me_and_stay_mine(world):
    c, h, ids, _ = world
    entries = [
        {"item_id": "alert:1", "state": "done", "snapshot": {"text": "Filler 2 jam", "type": "alert"}},
        {"item_id": "notification:2", "state": "done", "snapshot": {"text": "End of shift", "type": "notification"}},
        {"item_id": "review:3", "state": "snoozed", "until": iso(timedelta(hours=1)), "snapshot": {"text": "Review it"}},
    ]
    assert c.put("/me/inbox/state", json={"entries": entries}, headers=h["me"]).status_code == 200

    # A second device asks again and sees the same.
    got = {e["item_id"]: e for e in c.get("/me/inbox/state", headers=h["me"]).json()["entries"]}
    assert set(got) == {"alert:1", "notification:2", "review:3"}
    assert got["alert:1"]["state"] == "done" and got["alert:1"]["snapshot"]["text"] == "Filler 2 jam"
    assert got["review:3"]["state"] == "snoozed" and got["review:3"]["until"]

    # A colleague in the same company and a person in another company see nothing of it.
    assert c.get("/me/inbox/state", headers=h["mate"]).json()["entries"] == []
    assert c.get("/me/inbox/state", headers=h["other"]).json()["entries"] == []

    # Moving one back puts it in the inbox again.
    r = c.put("/me/inbox/state", json={"entries": [{"item_id": "alert:1", "state": "open"}]}, headers=h["me"])
    assert {e["item_id"] for e in r.json()["entries"]} == {"notification:2", "review:3"}


def test_a_snooze_that_ended_is_gone_and_bad_input_is_refused(world):
    c, h, ids, engine = world
    c.put("/me/inbox/state", json={"entries": [{"item_id": "alert:9", "state": "snoozed", "until": iso(timedelta(hours=1)),
                                                "snapshot": {"text": "x"}}]}, headers=h["me"])
    with engine.begin() as conn:      # time passes: the snooze ended an hour ago
        conn.execute(text("update inbox_item_state set until = now() - interval '1 hour' where user_id = :u"), {"u": ids["me"]})
    assert c.get("/me/inbox/state", headers=h["me"]).json()["entries"] == []

    past = c.put("/me/inbox/state", json={"entries": [{"item_id": "a", "state": "snoozed", "until": iso(-timedelta(minutes=5))}]},
                 headers=h["me"])
    far = c.put("/me/inbox/state", json={"entries": [{"item_id": "a", "state": "snoozed", "until": iso(timedelta(days=45))}]},
                headers=h["me"])
    assert past.status_code == 422 and far.status_code == 422
    assert past.json()["error"]["code"].startswith("STORE_")
