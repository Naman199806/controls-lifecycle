"""E2E (brief 225): a company goal flows down to a person. The admin sets the plant goal, the manager gets the
department's and splits it down, the technician accepts, checks in against the KPI movement and sees it on the
scorecard with an overdue ticket. Closing the quarter makes it read-only and copies it forward; a peer and another
company see nothing of it.

Real Postgres (STORE_TEST_DATABASE_URL or a testcontainer; skips otherwise), the real migrations, routes and RLS. The
org (brief 223) and the KPI values (brief 224) are fakes that follow docs/org-contract.md. No LLM, synthetic data.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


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

            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:
            pytest.skip(f"no Postgres for this test: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.goal')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container:
        container.stop()


class Org:
    """Brief 223 stand-in: admin <- manager <- (technician, peer)."""

    def __init__(self, boss):
        self.boss = boss

    def manager_of(self, u):
        return self.boss.get(u)

    def subtree(self, u, direct_only=False):
        direct = [k for k, v in self.boss.items() if v == u]
        return direct if direct_only else direct + [x for d in direct for x in self.subtree(d)]

    def can_see(self, viewer, person):
        return viewer == person or person in self.subtree(viewer)

    def owners_of(self, kind, target):
        return []


class Values:
    """Brief 224 stand-in: downtime minutes falling 4 a week."""

    def series(self, kpi_key, owner_kind, owner_id):
        monday = date.today() - timedelta(days=date.today().weekday())
        return [(monday - timedelta(weeks=2 - i), 100.0 - 4 * i) for i in range(3)]

    def kpis_for(self, user_id):
        return [{"kpi_key": "downtime_minutes", "value": 92.0, "status": "live"}]


@pytest.fixture
def world(engine, monkeypatch):
    from api.routes import goals as routes
    from store import plants, tenant_session, tickets
    from v3_harness import make_client, principal

    ids: dict = {}
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Goals E2E {uuid.uuid4().hex[:6]}"}).scalar_one()
        other = conn.execute(text("insert into tenant (name) values ('Other co') returning id")).scalar_one()
        for who, tenant, role in (("admin", tid, "owner"), ("manager", tid, "member"), ("tech", tid, "member"),
                                  ("peer", tid, "member"), ("outsider", other, "owner")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tenant, "u": uid, "r": role})
            ids[who] = (str(tenant), uid)
    with tenant_session(engine, ids["admin"][0], ids["admin"][1]) as s:
        plant = plants.create(s, "Lakeside")
        me = (ids["tech"][1], "Tess Vega")
        tickets.create(s, plant.id, title="Replace guide rail", by=me, owner=me,
                       due_on=date.today() - timedelta(days=2))
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    org = Org({ids["manager"][1]: ids["admin"][1], ids["tech"][1]: ids["manager"][1],
               ids["peer"][1]: ids["manager"][1]})
    client, who = make_client(routes.router)
    for route in routes.router.routes:      # the principal sits one level down, inside _reader / _writer
        for dep in route.dependant.dependencies:
            for inner in dep.dependencies:
                if inner.name == "principal":
                    client.app.dependency_overrides[inner.call] = lambda: who.current
    client.app.dependency_overrides[routes.get_org_factory] = lambda: (lambda s: org)
    client.app.dependency_overrides[routes.get_values_factory] = lambda: (lambda s: Values())

    def as_(name, scopes=WRITE):
        who.current = principal(tenant=ids[name][0], user=str(ids[name][1]), scopes=scopes)
        return client

    return {"as": as_, "ids": {k: str(v[1]) for k, v in ids.items()}, "tenant": ids["admin"][0],
            "plant": str(plant.id)}


def test_a_company_goal_cascades_to_a_person(world):
    as_, ids = world["as"], world["ids"]
    base = {"kpi_key": "downtime_minutes", "title": "Recover downtime minutes", "unit": "min",
            "baseline": 1000, "target": 900}
    company = as_("admin").post("/goals", json={**base, "owner_kind": "company", "owner_id": world["tenant"]})
    assert company.status_code == 201, company.text
    plant = as_("admin").post("/goals", json={**base, "owner_kind": "plant", "owner_id": world["plant"],
                                              "parent_goal_id": company.json()["id"]}).json()
    assert as_("manager").post("/goals", json={**base, "owner_kind": "plant",
                                               "owner_id": world["plant"]}).status_code == 403
    team = as_("admin").post(f"/goals/{plant['id']}/split", json={"parts": [
        {"owner_kind": "team", "owner_id": ids["manager"], "baseline": 1000, "target": 900}]}).json()
    assert team["cascade"]["ok"] and team["goals"][0]["status"] == "proposed"
    team_id = team["goals"][0]["id"]
    assert as_("manager").post(f"/goals/{team_id}/respond", json={"accept": True}).status_code == 200

    split = as_("manager").post(f"/goals/{team_id}/split", json={"parts": [
        {"owner_kind": "person", "owner_id": ids["tech"], "baseline": 100, "target": 60},
        {"owner_kind": "person", "owner_id": ids["peer"], "baseline": 900, "target": 880}]}).json()
    assert split["cascade"]["total"] == 940 and split["cascade"]["gap"] == 40
    mine = split["goals"][0]["id"]

    sent = as_("tech").post(f"/goals/{mine}/respond", json={"accept": False, "note": "70 is realistic"})
    assert sent.json()["agreement"] == "sent_back"
    far = (date.today() + timedelta(days=100)).isoformat()      # room for the trend, whatever today is
    assert as_("manager").put(f"/goals/{mine}", json={"target": 70, "due": far, "note": "OK, 70"}).status_code == 200
    accepted = as_("tech").post(f"/goals/{mine}/respond", json={"accept": True}).json()
    assert accepted["status"] == "on_track" and accepted["has_data"]

    detail = as_("tech").get(f"/goals/{mine}").json()
    assert detail["prefill"]["delta"] == -4 and [e["action"] for e in detail["history"]] == [
        "set", "sent_back", "changed", "accepted"]
    note = as_("tech").post(f"/goals/{mine}/checkins", json={"health": "on_track", "note": "Guide rail changed"})
    assert note.status_code == 201, note.text
    assert as_("manager").post(f"/goals/{mine}/checkins",
                               json={"health": "on_track", "note": "x"}).status_code == 403

    card = as_("tech").get("/me/scorecard").json()
    assert [g["id"] for g in card["goals"]] == [mine] and card["kpis"][0]["value"] == 92
    assert card["overdue_tickets"][0]["title"] == "Replace guide rail" and card["changes"]

    # the person sees the chain above their goal; the peer's goal stays hidden until the company turns peers on
    seen = {g["id"] for g in as_("tech", READ).get("/goals").json()["goals"]}
    assert seen == {company.json()["id"], plant["id"], team_id, mine}
    assert as_("outsider").get("/goals").json() == {"period": None, "goals": []}
    assert as_("outsider").get(f"/goals/{mine}").status_code == 404
    assert as_("tech", READ).post(f"/goals/{mine}/checkins", json={"health": "on_track", "note": "x"}).status_code == 403
    assert as_("admin").put("/goal-settings", json={"period_kind": "quarterly", "peers_see_goals": True}).status_code == 200
    assert len(as_("tech").get("/goals").json()["goals"]) == 5

    period = as_("admin").get("/goals").json()["period"]
    assert as_("manager").post(f"/goal-periods/{period['id']}/close").status_code == 403
    assert as_("admin").post(f"/goal-periods/{period['id']}/close").status_code == 200
    closed = as_("tech").post(f"/goals/{mine}/checkins", json={"health": "on_track", "note": "late"})
    assert closed.status_code == 409, closed.text
    next_day = date.fromisoformat(period["ends_on"]) + timedelta(days=1)
    nxt = as_("admin").post("/goal-periods", json={"day": next_day.isoformat()}).json()
    assert as_("admin").post(f"/goal-periods/{period['id']}/copy", json={"to_period_id": nxt["id"]}).json() == {"copied": 4}      # the peer never answered, so that one stays behind
