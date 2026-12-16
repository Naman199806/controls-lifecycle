"""E2E (brief 222): a real stop from the line's data is offered for this machine and linked to a ticket by its id; a new
label is told apart from the plant's own. Real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL).
A second tenant sees none of it.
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
        if raw.execute("select to_regclass('public.stop_reason')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_a_stop_is_suggested_and_linked_and_labels_are_the_plants(engine, monkeypatch):
    from store import tenant_session, tickets
    from v3_harness import make_client, principal

    from api.routes import stop_reasons as routes

    ids = {k: str(uuid.uuid4()) for k in ("ta", "tb", "ua", "ub", "plant", "line", "m1", "stop")}
    start = datetime.now(timezone.utc) - timedelta(hours=3)
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t, u in (("ta", "ua"), ("tb", "ub")):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[t], n=f"E2E suggest {t}")
            x("insert into auth.users (id) values (:u)", u=ids[u])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=ids[t], u=ids[u])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Plant')", p=ids["plant"], t=ids["ta"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Line 1')", l=ids["line"], t=ids["ta"], p=ids["plant"])
        x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'Press', 3)", m=ids["m1"], t=ids["ta"], l=ids["line"])
        x("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, planned, source) "
          "values (:i, :t, :l, :m, :k, :s, :e, 'F-401', false, 'file')", i=ids["stop"], t=ids["ta"], l=ids["line"], m=ids["m1"],
          k=f"e2e-suggest-{ids['ta']}", s=start, e=start + timedelta(minutes=12))

    monkeypatch.setattr(routes, "tenant_db", lambda p: tenant_session(engine, p.tenant_id, p.user_id))
    c, who = make_client(routes.router)
    who.current = principal(tenant=ids["ta"], user=ids["ua"])
    (stop,) = c.get(f"/machines/{ids['m1']}/stops").json()
    assert stop["stop_id"] == ids["stop"] and stop["fault_code"] == "F-401" and stop["minutes"] == 12

    me = (uuid.UUID(ids["ua"]), "Ana")
    with tenant_session(engine, ids["ta"], ids["ua"]) as s:
        t = tickets.create(s, uuid.UUID(ids["plant"]), title="Servo trips", by=me, owner=me, machine_id=uuid.UUID(ids["m1"]),
                           line_id=uuid.UUID(ids["line"]), labels=["torque"])
        tickets.add_link(s, t["id"], me, kind="caused_by", target="stop", ref=stop["stop_id"], label="Stop F-401", href=f"/machines/{ids['m1']}")
        assert [x["ref"] for x in tickets.get(s, t["id"])["links"]] == [ids["stop"]]
        assert tickets.unknown_labels(s, ["Torque", "safety", "gearbox"], plant_id=uuid.UUID(ids["plant"])) == ["gearbox"]
        assert tickets.unknown_labels(s, ["torque", "gearbox"], ticket_id=t["id"]) == ["gearbox"]

    who.current = principal(tenant=ids["tb"], user=ids["ub"])
    assert c.get(f"/machines/{ids['m1']}/stops").status_code == 404
    with tenant_session(engine, ids["tb"], ids["ub"]) as s:
        assert tickets.unknown_labels(s, ["torque"], plant_id=uuid.UUID(ids["plant"])) == ["torque"]
