"""E2E (brief 129): the line owner on the phone. A 40-minute stop alerts the owner once; with no response in 15 minutes
the backup steward is alerted; a review that waits reaches the backup with a deep link and is approved from the phone.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise); no network, no LLM, push is a fake.
Synthetic data only. Read-only toward the plant: stops are facts we read, alerts are ours.

1. Olga owns a line, Ben is the backup; both have a phone (push subscription). Erin is an engineer.
2. A seeded 40-minute unplanned stop (with its incident) is evaluated: ONE alert, to Olga only, deep-linking the incident.
   Evaluating again 5 minutes later adds nothing.
3. Erin publishes a guide change for review (backdated: it has waited 9 hours).
4. 16 minutes after the stop alert nobody responded: Ben is alerted (escalation) and Olga gets the waiting-review alert.
5. Another 16 minutes: the review alert escalates to Ben with the deep link to the change request.
6. Ben opens his alerts on the phone, follows the link and approves the review: it merges into line main with Ben as
   the named approver. Acknowledging the stop alert ends its escalation. Nothing else is sent.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write"})
T0 = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
GUIDE = "1. Check the starwheel for a jammed cap.\n2. Clear it.\n3. Reset E21 on the HMI."


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.alert_event')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0058 existed
                files = [MIGRATIONS / "0058_alerts.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def test_stop_alerts_owner_once_then_backup_then_approve_from_the_phone(engine, monkeypatch):
    from api.routes import alerts_rules, line_hub
    from store import alerts as repo
    from store import lines, machines, plants, service_session, tenant_session
    from v3_harness import make_client, principal
    from worker import jobs_alert_rules as job

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    olga, ben, erin = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        for u in (olga, ben, erin):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
        tid = conn.execute(text("insert into tenant (name) values ('Phone e2e') returning id")).scalar_one()
        for u, role in ((olga, "owner"), (ben, "member"), (erin, "member")):
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": u, "r": role})
    c, who = make_client(alerts_rules.router, line_hub.router)

    def as_(user):
        who.current = principal(tenant=str(tid), user=str(user), scopes=SCOPES)
        return c

    # 1. A line with an owner and a backup; each has a phone.
    with tenant_session(engine, tid, olga) as s:
        p = plants.create(s, "Akron bottling")
        ln = lines.create(s, p.id, "Filler line 1")
        m = machines.create(s, ln.id, "Filler", criticality=4)
    line = str(ln.id)
    r = as_(olga).put(f"/lines/{line}/stewards", json={"stewards": [
        {"user_id": str(olga), "role": "owner", "display_name": "Olga Owner"},
        {"user_id": str(ben), "role": "backup", "display_name": "Ben Backup"}]})
    assert r.status_code == 200, r.text
    ep = {"olga": "https://push.example.test/olga-phone-1", "ben": "https://push.example.test/ben-phone-1"}
    for who_, uid in (("olga", olga), ("ben", ben)):
        assert as_(uid).post("/me/push-subscriptions", json={"endpoint": ep[who_], "p256dh": "k", "auth": "a"}).status_code == 201
    mine = as_(olga).get(f"/lines/{line}/alert-rules").json()
    assert {x["kind"]: x["threshold"] for x in mine["rules"]}["line_down"] == 30        # sensible default for an owner

    # 2. A seeded 40-minute unplanned stop with its incident.
    dt, inc = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                          "reason_text, planned) values (:i, :t, :l, :m, :k, :a, :b, 'Infeed jam', false)"),
                     dict(i=dt, t=tid, l=ln.id, m=m.id, k=f"e2e-{dt}", a=T0 - timedelta(minutes=50), b=T0 - timedelta(minutes=10)))
        conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, started_at, downtime_event_id) "
                          "values (:i, :t, :m, :l, 'Filler infeed jam', :a, :d)"),
                     dict(i=inc, t=tid, m=m.id, l=ln.id, a=T0 - timedelta(minutes=50), d=dt))
    push = job.FakePush()
    out = job.evaluate_tenant(engine, tid, now=T0, push=push)
    assert out["alerts"] == 1 and out["pushed"] == 1
    assert [(e, p_["url"]) for e, p_ in push.sent] == [(ep["olga"], f"/incidents/{inc}")]
    olga_alerts = as_(olga).get("/me/alerts").json()
    assert [(a["kind"], a["escalated"]) for a in olga_alerts["items"]] == [("line_down", False)]
    assert as_(ben).get("/me/alerts").json()["items"] == []
    stop_alert = olga_alerts["items"][0]
    assert stop_alert["deep_link"] == f"/incidents/{inc}" and stop_alert["rule"] == "ALERT-THRESHOLD-1"
    assert job.evaluate_tenant(engine, tid, now=T0 + timedelta(minutes=5), push=push)["alerts"] == 0   # never twice

    # 3. Erin publishes a guide change for review; it has waited nine hours.
    w = as_(erin).post("/workspace/items", json={"kind": "troubleshooting", "title": "Filler jam E21", "body": GUIDE,
                                                 "line_id": line, "machine_id": str(m.id)}).json()
    cr = as_(erin).post(f"/lines/{line}/change-requests", json={
        "item_ids": [w["id"]], "title": "E21 guide", "reason": "Techs keep asking", "your_name": "Erin"}).json()
    assert cr["status"] == "open" and not cr["can_approve"]
    with engine.begin() as conn:
        conn.execute(text("update change_request set created_at = :t, updated_at = :t where id = :i"),
                     dict(t=T0 - timedelta(hours=9), i=cr["id"]))

    # 4. 16 minutes, no response: the backup is alerted; the owner hears about the waiting review.
    out = job.evaluate_tenant(engine, tid, now=T0 + timedelta(minutes=16), push=push)
    assert out["alerts"] == 2, out
    ben_alerts = as_(ben).get("/me/alerts").json()["items"]
    assert [(a["kind"], a["escalated"], a["deep_link"]) for a in ben_alerts] == [("line_down", True, f"/incidents/{inc}")]
    assert ben_alerts[0]["title"].startswith("No response:") and ben_alerts[0]["detail"].startswith("The line owner has not responded")
    kinds = sorted(a["kind"] for a in as_(olga).get("/me/alerts").json()["items"])
    assert kinds == ["line_down", "review_waiting"]
    assert ep["ben"] in [e for e, _ in push.sent]

    # 5. Still nothing from Olga: the review alert escalates to Ben with the link to the change request.
    out = job.evaluate_tenant(engine, tid, now=T0 + timedelta(minutes=32), push=push)
    assert out["alerts"] == 1, out
    ben_alerts = as_(ben).get("/me/alerts").json()["items"]
    review = next(a for a in ben_alerts if a["kind"] == "review_waiting")
    assert review["escalated"] and review["change_request_id"] == cr["id"]
    assert review["deep_link"] == f"/lines/{line}/hub/changes/{cr['id']}"

    # 6. Ben approves from the phone screen; the stop alert is acknowledged.
    got = as_(ben).get(f"/change-requests/{review['change_request_id']}").json()
    assert got["can_approve"] is True
    r = as_(ben).post(f"/change-requests/{review['change_request_id']}/reviews",
                      json={"decision": "approve", "comment": "From the phone: matches nights"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "merged" and r.json()["approver_name"] == "Ben Backup"
    stop_for_ben = next(a for a in ben_alerts if a["kind"] == "line_down")
    assert as_(ben).post(f"/me/alerts/{stop_for_ben['id']}/ack").json()["acknowledged_at"]
    assert as_(ben).get("/me/alerts/count").json()["unread"] == 1                      # the review escalation is still open
    as_(ben).post(f"/me/alerts/{review['id']}/ack")
    assert as_(ben).get("/me/alerts/count").json()["unread"] == 0
    assert job.evaluate_tenant(engine, tid, now=T0 + timedelta(hours=2), push=push)["alerts"] == 0   # nothing else, ever
    with service_session(engine) as sv:
        n = repo.evaluation_inputs(sv, tid, T0 + timedelta(hours=2))
    assert sum(1 for e in n.existing if e.kind == "line_down" and not e.is_escalation) == 1
