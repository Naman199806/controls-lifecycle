"""Line owner on the phone: alert rules, push subscriptions, my alerts (brief 129).

Validation and mapping run without a database; the flow runs on a real Postgres (all migrations, RLS) and skips
without STORE_TEST_DATABASE_URL. The router is not registered in api.main yet (lead-owned): mounted on a local app."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from sqlalchemy import text

from api.routes import alerts_rules as routes

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
READ = frozenset({"plant:read"})
EP = "https://push.example.test/send/route-test-1"


# ---- without a database -----------------------------------------------------------------------------

def test_validation():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=READ)
    lid = uuid.uuid4()
    bad = [{"kind": "coffee"}, {"kind": "line_down", "threshold": -5}, {"kind": "line_down", "quiet_start": "25:00", "quiet_end": "06:00"},
           {"kind": "line_down", "channel": "sms"}, {"kind": "line_down", "daily_cap": 0},
           {"kind": "line_down", "escalate_after_minutes": 0}]
    for r in bad:
        assert c.put(f"/lines/{lid}/alert-rules", json={"rules": [r]}).status_code == 422, r
    assert c.post("/me/push-subscriptions", json={"endpoint": "http://x.example/abcdef", "p256dh": "k", "auth": "a"}).status_code == 422
    assert c.post("/me/push-subscriptions", json={"endpoint": EP, "p256dh": "", "auth": "a"}).status_code == 422
    assert c.get("/me/alerts", params={"limit": 0}).status_code == 422


def test_rules_out_fills_defaults_per_role():
    lid = uuid.uuid4()
    saved = [N(kind="line_down", threshold=20.0, enabled=True, channel="push", quiet_start="22:00", quiet_end="06:00",
               utc_offset_minutes=-300, escalate_after_minutes=10, daily_cap=5)]
    out = routes.rules_out(lid, "owner", saved)
    assert [r.kind for r in out.rules] == list(routes.alerting.KINDS)
    d = {r.kind: r for r in out.rules}
    assert d["line_down"].saved and d["line_down"].threshold == 20.0 and d["line_down"].quiet_start == "22:00"
    assert not d["review_waiting"].saved and d["review_waiting"].threshold == 8 and d["line_down"].unit == "minutes"
    rev = {r.kind: r for r in routes.rules_out(lid, "reviewer", []).rules}
    assert rev["review_waiting"].threshold == 4 and rev["oee_below_target"].enabled is False


def test_event_out_links_a_review_to_its_change_request():
    cr = uuid.uuid4()
    base = dict(id=uuid.uuid4(), line_id=uuid.uuid4(), line_name="L", title="t", detail="d", reason_note="", rule="r",
                source="s", created_at=NOW, acknowledged_at=None, escalated_from=None)
    e = routes.event_out(N(kind="review_waiting", deep_link=f"/lines/x/hub/changes/{cr}", **base))
    assert e.change_request_id == cr and e.escalated is False and e.label == "Review waiting"
    assert routes.event_out(N(kind="line_down", deep_link=f"/lines/x/hub/changes/{cr}", **base)).change_request_id is None
    assert routes.event_out(N(kind="line_down", deep_link="/incidents/1", **{**base, "escalated_from": "k"})).escalated is True


# ---- on a real database ------------------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.alert_event')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0058 existed
                files = [REPO / "db" / "migrations" / "0058_alerts.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    out: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        ta = conn.execute(text("insert into tenant (name) values ('Alert Tenant A') returning id")).scalar_one()
        tb = conn.execute(text("insert into tenant (name) values ('Alert Tenant B') returning id")).scalar_one()
        for name, t, role in (("owner", ta, "owner"), ("backup", ta, "member"), ("other", tb, "owner")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": t, "u": uid, "r": role})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)

    def as_(name: str):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=READ)
        return c
    return as_


def a_line(engine, people) -> str:
    from store import line_hub as hub
    from store import lines, plants, tenant_session
    t, o = people["owner"]
    with tenant_session(engine, t, o) as s:
        p = plants.create(s, f"Alert plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Filler line")
        hub.set_stewards(s, ln.id, [hub.StewardIn(user_id=uuid.UUID(o), role="owner", display_name="Olga"),
                                    hub.StewardIn(user_id=uuid.UUID(people["backup"][1]), role="backup", display_name="Ben")])
    return str(ln.id)


def test_rules_roundtrip_per_person(engine, client, people):
    line = a_line(engine, people)
    c = client("owner")
    r = c.get(f"/lines/{line}/alert-rules").json()
    assert r["role"] == "owner" and all(not x["saved"] for x in r["rules"])
    put = c.put(f"/lines/{line}/alert-rules", json={"rules": [
        {"kind": "line_down", "threshold": 25, "quiet_start": "22:00", "quiet_end": "06:00", "utc_offset_minutes": -300,
         "escalate_after_minutes": 10, "daily_cap": 5}]})
    assert put.status_code == 200, put.text
    d = {x["kind"]: x for x in put.json()["rules"]}
    assert d["line_down"]["saved"] and d["line_down"]["threshold"] == 25 and d["line_down"]["quiet_end"] == "06:00"
    assert not d["review_waiting"]["saved"]
    b = client("backup").get(f"/lines/{line}/alert-rules").json()
    assert b["role"] == "backup" and all(not x["saved"] for x in b["rules"])        # the owner's rules are theirs alone
    assert {x["kind"]: x for x in b["rules"]}["line_down"]["threshold"] == 60
    assert client("other").get(f"/lines/{line}/alert-rules").status_code == 404      # another company's line


def test_push_and_inbox(engine, client, people):
    from store import alerts as repo
    from store import service_session
    line = a_line(engine, people)
    c = client("owner")
    assert c.post("/me/push-subscriptions", json={"endpoint": EP, "p256dh": "k", "auth": "a"}).status_code == 201
    assert client("backup").request("DELETE", "/me/push-subscriptions", json={"endpoint": EP}).status_code == 404
    t, o = people["owner"]
    cr = uuid.uuid4()
    with service_session(engine) as sv:
        repo.record_sends(sv, uuid.UUID(t), [
            repo.SendIn(uuid.UUID(o), uuid.UUID(line), "review_waiting", f"change_request:{cr}", "Review waiting: Jam guide",
                        "9 h", f"/lines/{line}/hub/changes/{cr}", "push", "ALERT-THRESHOLD-1", "src")], NOW)
    c = client("owner")
    page = c.get("/me/alerts", params={"open_only": "true"}).json()
    item = page["items"][0]
    assert page["unread"] >= 1 and item["change_request_id"] == str(cr) and item["label"] == "Review waiting"
    assert c.get("/me/alerts/count").json()["unread"] == page["unread"]
    assert client("backup").get(f"/me/alerts/{item['id']}").status_code == 404
    c = client("owner")
    ackr = c.post(f"/me/alerts/{item['id']}/ack")
    assert ackr.status_code == 200, ackr.text
    acked = ackr.json()
    assert acked["acknowledged_at"] is not None
    assert c.get("/me/alerts/count").json()["unread"] == page["unread"] - 1
    assert c.request("DELETE", "/me/push-subscriptions", json={"endpoint": EP}).status_code == 200
