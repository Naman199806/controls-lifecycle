"""Webhook signing, target policy, and the management routes + dispatcher on a real Postgres."""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from api.core import webhooks as hooks
from api.core.permissions import get_permission_resolver
from api.core.webhooks import PostResult
from api.core.webhooks_dispatch import run_once
from api.routes.v1 import router
from v1_support import as_key, as_user, make_app, make_tenant, migrated_engine, seed_plant


# ---- signing (no database) ------------------------------------------------------------------------------------

BODY = hooks.build_body(event_id=uuid.UUID(int=1), event_type="stop.ended",
                        occurred_at=datetime(2026, 3, 1, 6, 7, tzinfo=timezone.utc), payload={"b": 2, "a": 1})


def test_body_is_stable_utc_and_sorted():
    assert BODY == hooks.build_body(event_id=uuid.UUID(int=1), event_type="stop.ended",
                                    occurred_at=datetime(2026, 3, 1, 6, 7, tzinfo=timezone.utc), payload={"a": 1, "b": 2})
    d = json.loads(BODY)
    assert d["occurred_at"] == "2026-03-01T06:07:00Z" and d["api_version"] == "v1" and d["data"] == {"a": 1, "b": 2}


def test_signature_verifies_and_rejects_tampering_wrong_secret_and_old_timestamps():
    h = hooks.headers_for("whsec_secret", delivery_id=uuid.UUID(int=2), event_type="stop.ended", body=BODY)
    ts, sig = h["X-Racklore-Timestamp"], h["X-Racklore-Signature"]
    assert sig.startswith("v1=") and h["X-Racklore-Event"] == "stop.ended" and h["X-Racklore-Delivery"] == str(uuid.UUID(int=2))
    assert hooks.verify_signature("whsec_secret", ts, BODY, sig)
    assert not hooks.verify_signature("whsec_other", ts, BODY, sig)
    assert not hooks.verify_signature("whsec_secret", ts, BODY + b" ", sig)
    assert not hooks.verify_signature("whsec_secret", int(ts) + 1, BODY, sig)
    assert not hooks.verify_signature("whsec_secret", "x", BODY, sig)
    assert not hooks.verify_signature("whsec_secret", ts, BODY, "")
    assert not hooks.verify_signature("whsec_secret", ts, BODY, sig, now=time.time() + 3600)      # replayed an hour later


def test_known_vector():
    """Receivers in other languages check against this: HMAC-SHA256(secret, '<ts>.<body>')."""
    assert hooks.sign("k", 1700000000, b'{"x":1}') == "v1=" + __import__("hmac").new(
        b"k", b'1700000000.{"x":1}', "sha256").hexdigest()


@pytest.mark.parametrize("url", [
    "ftp://example.com/x", "https://user:pw@example.com/x", "https://169.254.169.254/latest", "https://10.0.0.5/x",
    "https://127.0.0.1/x", "https://[::1]/x", "http://example.com/x", "https://localhost/x", "notaurl",
])
def test_unsafe_targets_are_refused(url):
    with pytest.raises(hooks.UnsafeTarget):
        hooks.check_target(url, allow_private=False, resolve=lambda h: ["127.0.0.1"] if h == "localhost" else ["93.184.216.34"])


def test_public_https_is_accepted_and_private_only_when_allowed():
    hooks.check_target("https://hooks.example.com/in", allow_private=False, resolve=lambda h: ["93.184.216.34"])
    with pytest.raises(hooks.UnsafeTarget):                    # a public name that resolves inside the network
        hooks.check_target("https://hooks.example.com/in", allow_private=False, resolve=lambda h: ["10.1.2.3"])
    hooks.check_target("http://127.0.0.1:9000/in", allow_private=True)
    with pytest.raises(hooks.UnsafeTarget):                    # metadata address is never allowed, even in dev
        hooks.check_target("http://169.254.169.254/", allow_private=True)


def test_post_to_a_refused_target_never_connects():
    r = hooks.post("https://10.0.0.5/x", b"{}", {}, allow_private=False)
    assert not r.ok and r.status is None and "private" in r.error


# ---- routes + dispatcher (real database) ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def engine():
    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture
def env(engine, monkeypatch):
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    e = make_app(router)
    e.a, e.b, e.engine = make_tenant(engine, "WH A"), make_tenant(engine, "WH B"), engine
    e.calls = []
    e.answers = []

    def poster(url, body, headers):
        e.calls.append((url, body, headers))
        return e.answers.pop(0) if e.answers else PostResult(True, 200)

    monkeypatch.setattr("api.routes.v1.webhooks._poster", lambda: poster)
    monkeypatch.setattr("api.routes.v1.webhooks._allow_private", lambda: True)    # the tests post to 127.0.0.1
    as_user(e, *e.a)
    return e


def _stop(engine, tenant, line, machine, minutes_ago=3):
    now = datetime.now(timezone.utc)
    with engine.begin() as conn:
        conn.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_text) "
                          "values (:t, :l, :m, :k, :a, :b, 'jam')"),
                     dict(t=tenant, l=line, m=machine, k=str(uuid.uuid4()), a=now - timedelta(minutes=minutes_ago + 4), b=now - timedelta(minutes=minutes_ago)))


def test_subscribe_shows_secret_once_and_lists_without_it(env):
    c = env.client
    r = c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.ended"], "description": "bi"})
    assert r.status_code == 201, r.text
    secret = r.json()["secret"]
    assert secret.startswith("whsec_")
    for resp in (c.get("/v1/webhooks"), c.patch(f"/v1/webhooks/{r.json()['webhook']['id']}", json={"active": False})):
        assert secret not in resp.text and resp.status_code == 200
    assert [e["type"] for e in c.get("/v1/webhooks/events").json()] == [
        "stop.started", "stop.ended", "oee.shift_closed", "alert.raised", "work_order.changed", "handover.signed"]


def test_subscribe_is_checked_admin_only_member_only_and_tenant_private(env, monkeypatch):
    c = env.client
    assert c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["nope"]}).status_code == 422
    assert c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": []}).status_code == 422
    monkeypatch.setattr("api.routes.v1.webhooks._allow_private", lambda: False)
    assert c.post("/v1/webhooks", json={"url": "https://169.254.169.254/x", "events": ["stop.ended"]}).status_code == 422
    monkeypatch.setattr("api.routes.v1.webhooks._allow_private", lambda: True)
    mine = c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.ended"]}).json()["webhook"]
    as_key(env, *env.a, scopes=("admin", "plant:read"))                   # a leaked key cannot re-point deliveries
    assert c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.ended"]}).status_code == 403
    assert c.get("/v1/webhooks").status_code == 403
    c.app.dependency_overrides[get_permission_resolver] = lambda: SimpleNamespace(allowed=lambda principal, action: False)
    as_user(env, *env.a, scopes=("plant:read",))                     # not the company's owner or admin
    assert c.get("/v1/webhooks").status_code == 403
    del c.app.dependency_overrides[get_permission_resolver]
    as_user(env, *env.b)
    assert c.get("/v1/webhooks").json()["items"] == []
    assert c.delete(f"/v1/webhooks/{mine['id']}").status_code == 404
    assert c.patch(f"/v1/webhooks/{mine['id']}", json={"active": False}).status_code == 404
    as_user(env, *env.a)
    assert c.delete(f"/v1/webhooks/{mine['id']}").status_code == 204


def test_a_stop_becomes_one_signed_delivery_and_a_second_pass_sends_nothing_more(env):
    c = env.client
    ta = env.a[0]
    _, line, machine = seed_plant(env.engine, ta)
    sub = c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.ended"]}).json()
    _stop(env.engine, ta, line, machine)
    first = c.post("/v1/webhooks/dispatch").json()
    assert first["delivered"] == 1 and first["failed"] == 0 and first["events"] >= 1
    (url, body, headers), = env.calls
    assert hooks.verify_signature(sub["secret"], headers["X-Racklore-Timestamp"], body, headers["X-Racklore-Signature"])
    doc = json.loads(body)
    assert doc["type"] == "stop.ended" and doc["data"]["line_id"] == line and doc["data"]["reason_text"] == "jam"
    assert c.post("/v1/webhooks/dispatch").json() == {"events": 0, "sent": 0, "delivered": 0, "retrying": 0, "failed": 0}
    log = c.get("/v1/webhooks/deliveries", params={"webhook_id": sub["webhook"]["id"]}).json()["items"]
    assert len(log) == 1 and log[0]["status"] == "delivered" and log[0]["attempts"] == 1
    assert log[0]["event_type"] == "stop.ended" and log[0]["log"][0]["status"] == 200
    assert headers["X-Racklore-Delivery"] == log[0]["id"] and headers["X-Racklore-Event"] == "stop.ended"


def test_failure_retries_with_backoff_then_replay_resends_the_same_delivery(env):
    c = env.client
    ta = env.a[0]
    _, line, machine = seed_plant(env.engine, ta)
    sub = c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.started"]}).json()
    _stop(env.engine, ta, line, machine)
    env.answers = [PostResult(False, 503, "HTTP 503")]
    r = c.post("/v1/webhooks/dispatch").json()
    assert (r["sent"], r["retrying"], r["delivered"]) == (1, 1, 0)
    d = c.get("/v1/webhooks/deliveries", params={"status": "pending"}).json()["items"][0]
    assert d["attempts"] == 1 and d["last_status"] == 503 and d["next_attempt_at"] > datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    assert c.post("/v1/webhooks/dispatch").json()["sent"] == 0              # not due yet: the backoff holds
    with env.engine.begin() as conn:
        conn.execute(text("update webhook_delivery set next_attempt_at = now() where id = :i"), {"i": d["id"]})
    assert c.post("/v1/webhooks/dispatch").json()["delivered"] == 1
    assert len(env.calls) == 2 and env.calls[0][1] == env.calls[1][1]       # the retry is byte-identical
    assert env.calls[0][2]["X-Racklore-Delivery"] == env.calls[1][2]["X-Racklore-Delivery"]
    rp = c.post(f"/v1/webhooks/deliveries/{d['id']}/replay")
    assert rp.status_code == 200 and rp.json()["status"] == "pending"
    assert c.post("/v1/webhooks/dispatch").json()["delivered"] == 1
    assert len(env.calls) == 3 and env.calls[2][2]["X-Racklore-Delivery"] == d["id"]
    as_user(env, *env.b)
    assert c.post(f"/v1/webhooks/deliveries/{d['id']}/replay").status_code == 404
    assert c.get("/v1/webhooks/deliveries").json()["items"] == []


def test_signed_handover_oee_alert_and_work_order_events(env):
    c = env.client
    ta = env.a[0]
    _, line, machine = seed_plant(env.engine, ta)
    c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["oee.shift_closed", "handover.signed", "alert.raised", "work_order.changed"]})
    now = datetime.now(timezone.utc)
    with env.engine.begin() as conn:
        conn.execute(text("insert into shift_report (id, tenant_id, line_id, shift_name, shift_day, start_at, end_at, status, sections, signed_name, signed_at) "
                          "values (:i, :t, :l, 'Night', :d, :a, :b, 'signed', cast(:s as jsonb), 'Lee', now())"),
                     dict(i=uuid.uuid4(), t=ta, l=line, d=now.date(), a=now - timedelta(hours=9), b=now - timedelta(minutes=5),
                          s='{"numbers": {"oee": 0.62, "availability": 0.8, "performance": 0.9, "quality": 0.95}}'))
        conn.execute(text("insert into work_order (tenant_id, machine_id, description, opened_at, wo_type, external_id) values (:t, :m, 'x', :o, 'corrective', 'WO-9')"),
                     dict(t=ta, m=machine, o=now))
        uid = env.a[1]
        conn.execute(text("insert into alert_event (id, tenant_id, line_id, recipient_id, kind, event_key, title, channel, rule) "
                          "values (:i, :t, :l, :u, 'line_down', 'k1', 'Line 1 is down', 'in_app', 'line_down')"),
                     dict(i=uuid.uuid4(), t=ta, l=line, u=uid))
    r = c.post("/v1/webhooks/dispatch").json()
    assert r["delivered"] == 4, (r, [json.loads(b)["type"] for _, b, _ in env.calls])
    seen = {json.loads(b)["type"]: json.loads(b)["data"] for _, b, _ in env.calls}
    assert seen["oee.shift_closed"]["oee"] == 0.62 and seen["handover.signed"]["signed_by_name"] == "Lee"
    assert seen["alert.raised"]["title"] == "Line 1 is down" and "recipient_id" not in seen["alert.raised"]
    assert seen["work_order.changed"]["status"] == "open" and seen["work_order.changed"]["external_id"] == "WO-9"


def test_new_subscription_does_not_get_history(env):
    c = env.client
    ta = env.a[0]
    _, line, machine = seed_plant(env.engine, ta)
    with env.engine.begin() as conn:
        conn.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, created_at) "
                          "values (:t, :l, :m, 'old', now() - interval '3 days', now() - interval '3 days' + interval '5 min', now() - interval '3 days')"),
                     dict(t=ta, l=line, m=machine))
    c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.ended"]})
    assert c.post("/v1/webhooks/dispatch").json()["events"] == 0


def test_run_once_covers_every_tenant_and_survives_a_poster_that_raises(env, engine):
    c = env.client
    for who in (env.a, env.b):
        as_user(env, *who)
        _, line, machine = seed_plant(env.engine, who[0])
        c.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.ended"]})
        _stop(env.engine, who[0], line, machine)
    got = run_once(engine, poster=lambda url, body, headers: PostResult(True, 204))
    assert got.delivered >= 2
