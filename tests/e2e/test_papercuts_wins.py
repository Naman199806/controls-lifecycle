"""E2E (brief 264): papercuts and my wins, over the real API on real Postgres with row-level security (skips without
STORE_TEST_DATABASE_URL; one fresh database per module). A person flags a papercut with a screenshot, an admin answers
it, the reporter reads the reply, a colleague and a second company see none of it, and My wins counts only the caller's
own closed work and has no way to name anyone else.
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
        if raw.execute("select to_regclass('public.papercut')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0245_papercut.sql"]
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

    from api.routes import papercuts as routes

    ids = {k: str(uuid.uuid4()) for k in ("ta", "tb", "me", "mate", "other", "boss")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t in ("ta", "tb"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[t], n=f"Papercuts {t}")
        for u, t in (("me", "ta"), ("mate", "ta"), ("other", "tb"), ("boss", "ta")):
            x("insert into auth.users (id) values (:u)", u=ids[u])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=ids[t], u=ids[u], r="admin" if u == "boss" else "member")

    @contextmanager
    def db(principal):
        with tenant_session(engine, principal.tenant_id, principal.user_id) as s:
            yield s

    monkeypatch.setattr(routes, "tenant_db", db)
    from fastapi.testclient import TestClient

    client = TestClient(make_app(routes.router), raise_server_exceptions=False)
    headers = {u: auth(ids[u], ids["tb" if u == "other" else "ta"]) for u in ("me", "mate", "other", "boss")}
    return client, headers, ids, engine


PNG = "data:image/png;base64,aGVsbG8="


def test_flag_answer_and_read_the_reply(world):
    c, h, ids, _ = world
    r = c.post("/papercuts", json={"text": "Saving a fix takes four clicks", "page": "/tickets", "role": "Controls", "screenshot": PNG}, headers=h["me"])
    assert r.status_code == 201, r.text
    pid = r.json()["id"]

    # The reporter sees theirs; a colleague sees none; another company sees none.
    assert [p["id"] for p in c.get("/me/papercuts", headers=h["me"]).json()["items"]] == [pid]
    assert c.get("/me/papercuts", headers=h["mate"]).json()["items"] == []
    assert c.get("/papercuts", headers=h["mate"]).status_code == 403
    assert c.get("/papercuts/%s/screenshot" % pid, headers=h["mate"]).status_code in (403, 404)

    # An admin sees all, opens the picture, and answers.
    listed = c.get("/papercuts", headers=h["boss"]).json()["items"]
    assert [p["id"] for p in listed] == [pid] and listed[0]["has_screenshot"]
    assert c.get("/papercuts/%s/screenshot" % pid, headers=h["boss"]).content == b"hello"
    assert c.patch("/papercuts/%s" % pid, json={"reply": "x"}, headers=h["mate"]).status_code == 403
    done = c.patch("/papercuts/%s" % pid, json={"status": "planned", "reply": "Next release."}, headers=h["boss"])
    assert done.status_code == 200 and done.json()["status"] == "planned"

    # The reporter reads the reply, then it counts as read.
    mine = c.get("/me/papercuts", headers=h["me"]).json()
    assert mine["unread_replies"] == 1 and mine["items"][0]["reply"] == "Next release."
    assert c.post("/me/papercuts/seen", headers=h["me"]).status_code == 204
    assert c.get("/me/papercuts", headers=h["me"]).json()["unread_replies"] == 0
    assert c.get("/papercuts", headers=h["other"]).status_code == 403


def test_my_wins_are_mine_alone(world):
    c, h, ids, engine = world
    a = c.get("/me/wins", headers=h["me"]).json()
    assert a["personal"] is True and a["sentence"].startswith("Nothing closed yet")
    assert {i["key"] for i in a["items"]} == {"tickets", "pm", "rounds", "fixes"}
    # Nothing in the route names a person: extra query values change nothing and a person path does not exist.
    assert c.get("/me/wins", params={"user_id": ids["boss"]}, headers=h["me"]).json() == a
    assert c.get("/me/wins/" + ids["boss"], headers=h["me"]).status_code == 404
    assert c.get("/me/wins", params={"week": "not-a-week"}, headers=h["me"]).status_code == 422
