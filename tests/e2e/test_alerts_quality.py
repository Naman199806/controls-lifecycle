"""E2E (brief 240): alerts people trust. A chattering sensor is ONE alert with a count, flagged and visible on the health page;
the owner acknowledges it with one tap; a muted rule shows as muted (with who, why, until when) and nothing is lost; an
alert nobody acknowledges goes once to the owner's manager.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise); no network, no LLM, push is a fake.
Synthetic data only. Read-only toward the plant: stops are facts we read, alerts are ours.

1. Olga owns Filler line 1, Ben is her backup, Marta is Olga's manager (org chart). The line's setting: line down at 5 minutes.
2. Seven 6-minute stops inside one hour: ONE alert for Olga, count 7, flagged chattering, and it says why (6 minutes vs 5).
3. The health page names the chattering rule, the noisiest rule (7) and a "tune this rule" link.
4. Olga acknowledges from the phone: state acknowledged. An acknowledged alert never goes to a manager.
5. Olga mutes line-down for 2 hours with a reason: a new stop sends nothing, the line shows it as muted, the audit says who and why.
6. Un-mute: the stop still holds, so the alert goes out (muted is not gone). Nobody acknowledges it: after the manager window it
   goes to Marta exactly once, however many times the job runs.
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
        if raw.execute("select to_regclass('public.alert_fire')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0240 existed
                files = [MIGRATIONS / "0240_alert_quality.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def test_chattering_group_health_ack_mute_and_manager_escalation_once(engine, monkeypatch):
    from api.routes import alerts_quality, alerts_rules, line_hub
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal
    from worker import jobs_alert_rules as job

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    clock = [T0 + timedelta(minutes=2)]                                     # the API's clock, moved along with the worker's
    monkeypatch.setattr(alerts_quality, "_now", lambda: clock[0])
    olga, ben, marta = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        for u in (olga, ben, marta):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
        tid = conn.execute(text("insert into tenant (name) values ('Quality e2e') returning id")).scalar_one()
        for u, role in ((olga, "owner"), (ben, "member"), (marta, "member")):
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": u, "r": role})
        for u, name in ((olga, "Olga Owner"), (marta, "Marta Manager")):
            conn.execute(text("insert into org_person (tenant_id, id, name, joined) values (:t, :u, :n, true)"), {"t": tid, "u": u, "n": name})
        boss = uuid.uuid4()
        conn.execute(text("insert into org_position (id, tenant_id, person_id, title, level) values (:i, :t, :u, 'Plant manager', 'manager')"),
                     {"i": boss, "t": tid, "u": marta})
        conn.execute(text("insert into org_position (id, tenant_id, person_id, title, level, reports_to_position_id) "
                          "values (:i, :t, :u, 'Line owner', 'lead', :b)"), {"i": uuid.uuid4(), "t": tid, "u": olga, "b": boss})
    c, who = make_client(alerts_rules.router, alerts_quality.router, line_hub.router)

    def as_(user):
        who.current = principal(tenant=str(tid), user=str(user), scopes=SCOPES)
        return c

    # 1. The line, its people and its setting.
    with tenant_session(engine, tid, olga) as s:
        p = plants.create(s, "Akron bottling")
        ln = lines.create(s, p.id, "Filler line 1")
        m = machines.create(s, ln.id, "Filler", criticality=4)
    line = str(ln.id)
    assert as_(olga).put(f"/lines/{line}/stewards", json={"stewards": [
        {"user_id": str(olga), "role": "owner", "display_name": "Olga Owner"},
        {"user_id": str(ben), "role": "backup", "display_name": "Ben Backup"}]}).status_code == 200
    saved = as_(olga).put(f"/alerts/line-settings/{line}", json={"thresholds": {"line_down": 5}, "chatter_limit_per_hour": 5})
    assert saved.status_code == 200, saved.text

    # 2. Seven 6-minute stops inside one hour.
    with engine.begin() as conn:
        for i in range(7):
            start = T0 - timedelta(minutes=55 - i * 7)
            dt = uuid.uuid4()
            conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                              "reason_text, planned) values (:i, :t, :l, :m, :k, :a, :b, 'Sensor flicker', false)"),
                         dict(i=dt, t=tid, l=ln.id, m=m.id, k=f"q-{dt}", a=start, b=start + timedelta(minutes=6)))
    push = job.FakePush()
    out = job.evaluate_tenant(engine, tid, now=T0, push=push)
    assert out["alerts"] == 1 and out["held_duplicate_window"] == 6, out
    items = as_(olga).get("/me/alerts").json()["items"]
    assert len(items) == 1
    a = items[0]
    assert a["occurrence_count"] == 7 and a["chattering"] is True and a["state"] == "open"
    assert "6 minutes" in a["why"] and "5 minutes" in a["why"] and a["why_rule_id"] == "ALERT-THRESHOLD-1"
    assert a["tune_link"].startswith("/alerts/settings?kind=line_down") and a["deep_link"]
    assert job.evaluate_tenant(engine, tid, now=T0 + timedelta(minutes=1), push=push)["alerts"] == 0
    assert as_(olga).get("/me/alerts").json()["items"][0]["occurrence_count"] == 7          # a re-run never inflates the count

    # 3. The health page.
    h = as_(olga).get("/alerts/health", params={"line_id": line, "hours": 24 * 30})
    assert h.status_code == 200, h.text
    health = h.json()
    assert [(x["kind"], x["fires_last_hour"] >= 6) for x in health["chattering"]] == [("line_down", True)]
    assert health["noisiest"][0]["count"] == 7 and health["noisiest"][0]["tune_link"].startswith("/alerts/settings?")
    assert health["people"][0]["name"] == "Olga Owner" and health["people"][0]["alerts"] == 7
    assert health["source"].startswith("Alert quality rules")

    # 4. One tap acknowledges; an acknowledged alert is not escalated to the manager.
    assert as_(olga).post(f"/me/alerts/{a['id']}/ack").json()["state"] == "acknowledged"
    out = job.evaluate_tenant(engine, tid, now=T0 + timedelta(hours=3), push=push)
    assert out["escalated_to_manager"] == 0
    assert as_(marta).get("/me/alerts").json()["items"] == []

    clock[0] = T0 + timedelta(hours=3)
    # 5. Mute line-down for two hours, with a reason. A new stop sends nothing; the line says so.
    m1 = as_(olga).post("/alerts/mutes", json={"line_id": line, "kind": "line_down", "reason": "Sensor swap in progress", "hours": 2})
    assert m1.status_code == 201, m1.text
    new_start = T0 + timedelta(hours=3, minutes=-20)
    dt = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                          "reason_text, planned) values (:i, :t, :l, :m, :k, :a, :b, 'Infeed jam', false)"),
                     dict(i=dt, t=tid, l=ln.id, m=m.id, k=f"q-{dt}", a=new_start, b=new_start + timedelta(minutes=12)))
    out = job.evaluate_tenant(engine, tid, now=T0 + timedelta(hours=3), push=push)
    assert out["alerts"] == 0 and out.get("held_muted") == 1, out
    shown = as_(olga).get("/alerts/health", params={"line_id": line}).json()["muted"]
    assert [(x["label"], x["reason"]) for x in shown] == [("Line down", "Sensor swap in progress")]
    audit = as_(olga).get("/alerts/mutes/audit", params={"line_id": line}).json()
    assert [(x["action"], x["actor"], x["reason"]) for x in audit] == [("mute", str(olga), "Sensor swap in progress")]

    # 6. Un-mute: the stop still holds, so the alert goes out. Nobody acknowledges: Marta hears once, never twice.
    assert as_(olga).post(f"/alerts/mutes/{m1.json()['id']}/end").status_code == 200
    assert [x["action"] for x in as_(olga).get("/alerts/mutes/audit", params={"line_id": line}).json()] == ["unmute", "mute"]
    t1 = T0 + timedelta(hours=3, minutes=5)
    clock[0] = t1
    assert job.evaluate_tenant(engine, tid, now=t1, push=push)["alerts"] == 1
    out = job.evaluate_tenant(engine, tid, now=t1 + timedelta(minutes=61), push=push)
    assert out["escalated_to_manager"] == 1, out
    for later in (62, 90, 180):
        assert job.evaluate_tenant(engine, tid, now=t1 + timedelta(minutes=later), push=push)["escalated_to_manager"] == 0
    got = as_(marta).get("/me/alerts").json()["items"]
    assert [(g["escalated"], g["rule"]) for g in got] == [(True, "ALERT-ESCALATE-2")]
    assert got[0]["title"].startswith("No response:")
