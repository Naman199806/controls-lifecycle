"""IT review routes on a real Postgres (all migrations, RLS, the service session behind the public link): send the
pack -> reviewer asks -> admin answers -> reviewer approves -> the pilot clock starts; expired link refused; another
tenant sees none of it. Needs STORE_TEST_DATABASE_URL; skips otherwise."""
from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)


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
        if raw.execute("select to_regclass('public.it_review')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0048 existed
                done = raw.execute("select to_regclass('public.plan')").fetchone()[0] is not None
                files = ([] if done else [REPO / "db" / "migrations" / "0047_plans.sql"]) + [
                    REPO / "db" / "migrations" / "0048_it_review.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("IT Review Tenant A", "IT Review Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


class Clock:
    now = NOW


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import it_review, plans

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(it_review, "get_engine", lambda: engine)
    monkeypatch.setenv("IT_REVIEW_LINK_SECRET", "db-test-secret")
    c, who = make_client(plans.router, it_review.router)
    clock = Clock()
    ov = c.app.dependency_overrides
    ov[plans.get_plans_today] = lambda: clock.now.date()
    ov[it_review.get_review_today] = lambda: clock.now.date()
    ov[it_review.get_review_now] = lambda: clock.now
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=frozenset({"plant:read", "plant:write"}))
    return c, who, clock


def test_pack_question_answer_approve_on_real_store_with_rls(engine, client, tenants):
    from store import lines, plants, tenant_session

    c, who, clock = client
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        plant = plants.create(s, "Plant IT")
        line = lines.create(s, plant.id, "Filler line 1")
    r = c.post(f"/plants/{plant.id}/pilot", json={
        "line_id": str(line.id), "criteria": [{"key": "discontinued_no_spare"}, {"key": "mttr_repeat_faults"}]})
    assert r.status_code == 201, r.text
    pid = r.json()["plan"]["id"]

    a = c.post(f"/plans/{pid}/it-review/send", json={"reviewer_email": "ida@plant.example", "expires_in_days": 7})
    assert a.status_code == 200, a.text
    t = a.json()["link"].removeprefix("/it-review/")
    assert c.get(f"/plans/{pid}").json()["plan"]["status"] == "proposed"

    pub = c.get(f"/public/it-review/{t}")
    assert pub.status_code == 200, pub.text and pub.json()["plant_name"] == "Plant IT"
    assert c.post(f"/public/it-review/{t}/questions", json={"question": "Where is data stored?",
                                                            "name": "Ida IT"}).status_code == 201
    qid = c.get(f"/plans/{pid}/it-review").json()["questions"][0]["id"]
    assert c.post(f"/plans/{pid}/it-review/questions/{qid}/answer",
                  json={"answer": "One region you choose.", "doc_links": ["docs/security/data-inventory.md"]}
                  ).status_code == 200

    clock.now = NOW + timedelta(days=2)
    ok = c.post(f"/public/it-review/{t}/decision", json={"decision": "approved", "name": "Ida IT",
                                                         "checklist": ["data_flow", "read_only", "storage", "deployment",
                                                                       "sub_processors", "export_deletion"]})
    assert ok.status_code == 200, ok.text
    cl = c.get(f"/plans/{pid}/clock").json()
    assert (cl["stage"], cl["start"], cl["results_due"]) == ("active", "2027-01-06", "2027-01-30")

    clock.now = NOW + timedelta(days=7)
    assert c.get(f"/public/it-review/{t}").status_code == 410

    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=who.current.scopes)
    assert c.get(f"/plans/{pid}/it-review").status_code == 404
    assert c.get(f"/plans/{pid}/clock").status_code == 404
    assert c.post(f"/plans/{pid}/it-review/questions/{qid}/answer", json={"answer": "x"}).status_code == 404
    with tenant_session(engine, tenants[1][0], tenants[1][1]) as s:
        assert s.conn.execute(text("select count(*) from it_review_question")).scalar_one() == 0
    assert date.fromisoformat(cl["end"]) == date(2027, 2, 4)
