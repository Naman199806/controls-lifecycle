"""E2E (brief 204): a ticket assigned to a technician reaches their email, once the plant admin turned email on.

Real Postgres (RLS on), the real API routes, the real worker sender and a fake SMTP server on 127.0.0.1: nothing
leaves the machine. Synthetic data only. Outbound only; nothing here writes to a PLC, MES or CMMS.

1. Olga (plant admin) saves the company's SMTP settings. Saved, they are OFF and untested: an assignment sent now
   reaches Tom's inbox only, no email.
2. Olga sends a test message. The worker sends it to the fake SMTP server and marks the channel tested; she turns email on.
3. A ticket is assigned to Tom (the hook 203's ticket routes call: ``store.notification_events.emit``). Tom gets the
   in-app message and ONE email in plant words with a link back and a no-login unsubscribe link. Ticking again sends nothing twice.
4. The SMTP server refuses for a minute: the email is retried with backoff, the log says retried, then it goes out.
5. A restricted ticket: the email says only "You have a restricted ticket".
6. Tom follows the unsubscribe link (no login, signed token). The next assignment reaches his inbox, not his email.
"""
from __future__ import annotations

import os
import smtplib
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "worker" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write"})
T0 = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
KEY = "e2e-signing-key"
APP = "https://app.example"


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.notification_event')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted(MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_assigned_ticket_reaches_the_technicians_email(engine, monkeypatch):
    from fake_servers import FakeSmtp
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from store import notification_events as ne
    from store import tenant_session
    from v3_harness import make_client, principal
    from worker.schedules import channels as ch
    from worker.schedules.jobs import queue_tick_all

    from api.routes import notifications as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    monkeypatch.setenv("NOTIFY_SIGNING_KEY", KEY)
    monkeypatch.setenv("APP_URL", APP)
    smtp = FakeSmtp()
    try:
        olga, tom = uuid.uuid4(), uuid.uuid4()
        with engine.begin() as conn:
            conn.execute(text("alter table auth.users add column if not exists email text"))
            for u, mail in ((olga, "olga@plant.example"), (tom, "tom@plant.example")):
                conn.execute(text("insert into auth.users (id, email) values (:u, :e)"), {"u": u, "e": mail})
            tid = conn.execute(text("insert into tenant (name) values ('Notify e2e') returning id")).scalar_one()
            for u, role in ((olga, "owner"), (tom, "member")):
                conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                             {"t": tid, "u": u, "r": role})
        client, who = make_client(routes.router)
        pub = FastAPI()
        pub.include_router(routes.public_router)
        public = TestClient(pub)
        as_olga = lambda: setattr(who, "current", principal(tenant=tid, user=olga, scopes=SCOPES)) or client  # noqa: E731
        as_tom = lambda: setattr(who, "current", principal(tenant=tid, user=tom, scopes=frozenset({"plant:read"}))) or client  # noqa: E731

        clock = {"now": T0}
        sink = lambda channel, cfg: ch.SmtpSink(cfg, smtp_factory=lambda host, port, timeout: smtplib.SMTP(host, port, timeout=timeout))  # noqa: E731

        def tick(**move):
            clock["now"] += timedelta(**move)
            return queue_tick_all(engine, at=clock["now"], sink_factory=sink)

        def assign(title, key, **kw):
            with tenant_session(engine, tid, olga) as s:
                assert ne.emit(s, ne.EventIn("ticket_assigned", title, key, link="/tickets/1042", assigned_to=[tom], **kw))

        # 1. saved, but off and untested: nothing leaves
        r = as_olga().put("/notifications/channels/email", json={"enabled": True, "config": {
            "host": "127.0.0.1", "port": smtp.port, "sender": "plant@example.com", "starttls": False}})
        assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["live"] is False
        assert as_olga().put("/notifications/channels/email/enabled", json={"enabled": True}).status_code == 409
        assign("Filler 2 jam", "t1-before")
        tick(seconds=1)
        assert smtp.messages == []
        inbox = as_tom().get("/me/inbox").json()
        assert [i["subject"] for i in inbox["items"]] == ["Assigned to you: Filler 2 jam"]

        # 2. a test message, then on
        assert as_olga().post("/notifications/channels/email/test").status_code == 202
        tick(seconds=1)
        [test_mail] = smtp.messages
        assert test_mail["To"] == "olga@plant.example" and "test" in test_mail["Subject"].lower()
        email = {c["channel"]: c for c in as_olga().get("/notifications/channels").json()["items"]}["email"]
        assert email["tested_at"] and email["last_test"]["ok"] is True and email["live"] is False
        assert as_olga().put("/notifications/channels/email/enabled", json={"enabled": True}).json()["live"] is True

        # 3. a ticket is assigned to Tom
        assign("Filler 2 jam, again", "t2")
        tick(seconds=1)
        tom_mail = [m for m in smtp.messages if m["To"] == "tom@plant.example"]
        assert len(tom_mail) == 1 and tom_mail[0]["Subject"] == "Assigned to you: Filler 2 jam, again"
        body = tom_mail[0].get_payload()
        assert f"{APP}/tickets/1042" in body and "/unsubscribe?token=" in body
        token = body.split("token=")[1].split()[0]
        tick(seconds=30)
        assert len([m for m in smtp.messages if m["To"] == "tom@plant.example"]) == 1       # once

        # 4. the server refuses: retried with backoff, then it goes out
        smtp.reject = True
        assign("Line 1 stopped", "t3")
        tick(seconds=1)
        log = as_olga().get("/notifications/deliveries?channel=email&status=pending").json()["items"]
        assert [d["subject"] for d in log] == ["Assigned to you: Line 1 stopped"] and log[0]["attempts"] == 1
        assert log[0]["retried"] is True and log[0]["next_attempt_at"] and log[0]["error"].startswith("SMTP")
        smtp.reject = False
        tick(seconds=30)
        assert len([m for m in smtp.messages if m["To"] == "tom@plant.example"]) == 1       # not due yet
        tick(seconds=40)
        assert len([m for m in smtp.messages if m["To"] == "tom@plant.example"]) == 2
        sent = {d["subject"]: d for d in as_olga().get("/notifications/deliveries?channel=email").json()["items"]}
        assert sent["Assigned to you: Line 1 stopped"]["status"] == "sent" and sent["Assigned to you: Line 1 stopped"]["retried"]

        # 5. restricted: nothing but the fact
        assign("Operator injured at press 4", "t4", restricted=True)
        tick(seconds=1)
        last = [m for m in smtp.messages if m["To"] == "tom@plant.example"][-1]
        assert last["Subject"] == "You have a restricted ticket" and "injured" not in last.as_string()
        assert "You have a restricted ticket" in {i["subject"] for i in as_tom().get("/me/inbox").json()["items"]}
        assert "injured" not in str(as_olga().get("/notifications/deliveries").json())

        # 6. the unsubscribe link, no login
        assert public.post("/public/unsubscribe", json={"token": token + "x"}).status_code == 404
        assert public.post("/public/unsubscribe", json={"token": token}).json() == {"channel": "email", "done": True}
        assert as_tom().get("/me/notification-modes").json()["modes"]["email"] == "off"
        before = len(smtp.messages)
        assign("Filler 3 jam", "t5")
        tick(seconds=1)
        assert len(smtp.messages) == before
        assert as_tom().get("/me/inbox").json()["items"][0]["subject"] == "Assigned to you: Filler 3 jam"
    finally:
        smtp.close()
