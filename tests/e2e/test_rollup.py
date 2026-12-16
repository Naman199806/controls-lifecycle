"""E2E (brief 219): the plant and company roll-up on real Postgres with row-level security.

Two plants with five weeks of production. Line "Filler" falls in the last two weeks; the second plant has a line missing a
weekday, so its week is not trusted and the whole plant stays out of the company total. An admin gives a
member the operations role; only then do they see the company view. A second tenant sees nothing. Read-only toward plant
systems. Skips without STORE_TEST_DATABASE_URL (one fresh database per module).
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
UTC = timezone.utc
MONDAY = date(2026, 12, 7)                      # the last finished week at the test's "now" (2026-W50)
NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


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
        if raw.execute("select to_regclass('public.operations_member')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0219_operations_role.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_company_rollup_access_weighting_and_isolation(engine, monkeypatch):
    from api.routes import rollup as routes
    from v3_harness import make_client, principal

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "other", "boss", "ops", "stranger", "p1", "p2", "filler", "packer", "press")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for k in ("tenant", "other"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[k], n=k)
        for k, tk, role in (("boss", "tenant", "owner"), ("ops", "tenant", "member"), ("stranger", "other", "owner")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=ids[tk], u=ids[k], r=role)
        t = ids["tenant"]
        for p, n in (("p1", "Akron"), ("p2", "Toledo")):
            x("insert into plant (id, tenant_id, name) values (:p, :t, :n)", p=ids[p], t=t, n=n)
        for ln, p, n in (("filler", "p1", "Filler"), ("packer", "p1", "Packer"), ("press", "p2", "Press")):
            x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, :n)", l=ids[ln], t=t, p=ids[p], n=n)
            x("insert into line_shift_calendar (line_id, tenant_id, tz, shifts) values (:l, :t, 'UTC', "
              "'[{\"name\":\"A\",\"start\":\"06:00\",\"end\":\"14:00\"}]')", l=ids[ln], t=t)
            x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'M', 3)",
              m=str(uuid.uuid5(uuid.NAMESPACE_DNS, ids[ln])), t=t, l=ids[ln])
            for w in range(5):
                good = 600 if ln == "filler" and w < 2 else 1000
                for d in range(5):
                    if ln == "press" and w == 0 and d == 2:
                        continue                                      # a weekday with no data: not trusted
                    a = datetime.combine(MONDAY - timedelta(days=7 * w - d), datetime.min.time(), tzinfo=UTC) + timedelta(hours=6)
                    x("insert into production_run (tenant_id, line_id, natural_key, shift, started_at, ended_at, good_count, "
                      "scrap_count, ideal_cycle_seconds) values (:t, :l, :k, 'A', :a, :b, :g, 0, 20)",
                      t=t, l=ids[ln], k=f"{ln}-{w}-{d}", a=a, b=a + timedelta(hours=8), g=good)
                stop = datetime.combine(MONDAY - timedelta(days=7 * w), datetime.min.time(), tzinfo=UTC) + timedelta(hours=8)
                x("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                  "reason_code, planned) values (:t, :l, :m, :k, :a, :b, :r, false)", t=t, l=ids[ln],
                  m=str(uuid.uuid5(uuid.NAMESPACE_DNS, ids[ln])), k=f"{ln}-s{w}", a=stop, b=stop + timedelta(minutes=30),
                  r=None if ln == "press" else "JAM")
        x("insert into stop_reason (id, tenant_id, stop_id, reason_id, reason_label) select gen_random_uuid(), tenant_id, "
          "id, 'jam', 'Jam' from downtime_event where tenant_id = :t and line_id <> :press", t=t, press=ids["press"])

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    client, who = make_client(routes.router)

    # a plain member sees neither view
    who.current = principal(tenant=ids["tenant"], user=ids["ops"])
    assert client.get("/company/overview").status_code == 403
    assert client.get(f"/plants/{ids['p1']}/overview").status_code == 403
    assert client.put(f"/company/operations/{ids['ops']}").status_code == 403        # cannot give it to themselves

    who.current = principal(tenant=ids["tenant"], user=ids["boss"])
    given = client.put(f"/company/operations/{ids['ops']}")
    assert given.status_code == 200, given.text
    assert [p["operations"] for p in given.json()["people"] if p["user_id"] == ids["ops"]] == [True]

    who.current = principal(tenant=ids["tenant"], user=ids["ops"])
    body = client.get("/company/overview").json()
    akron, toledo = body["plants"]
    assert akron["plant_name"] == "Akron" and toledo["plant_name"] == "Toledo"
    assert toledo["trusted"] is False and "No data on 1 weekday" in toledo["trust_reasons"][0]
    assert [p["plant_name"] for p in body["excluded_plants"]] == ["Toledo"]
    assert body["totals"]["lines_counted"] == 2 and body["totals"]["oee"] == pytest.approx(akron["totals"]["oee"])
    flags = {h["line_name"]: {f["kind"] for f in h["flags"]} for h in body["help"]}
    assert "oee_fall" in flags["Filler"] and "coverage" in flags["Press"] and "Packer" not in flags
    assert [l["line_name"] for r in body["losses"]["reasons"] for l in r["lines"]] == ["Filler", "Packer"]

    plant = client.get(f"/plants/{ids['p1']}/overview").json()
    assert [r["line_name"] for r in plant["lines"]] == ["Filler", "Packer"]
    weights = [r["planned_minutes"] for r in plant["lines"]]
    assert plant["totals"]["oee"] == pytest.approx(
        sum(r["oee"] * w for r, w in zip(plant["lines"], weights)) / sum(weights), abs=1e-5)

    who.current = principal(tenant=ids["other"], user=ids["stranger"])
    assert client.get("/company/overview").json()["plants"] == []
    assert client.get(f"/plants/{ids['p1']}/overview").status_code in (403, 404)

    who.current = principal(tenant=ids["tenant"], user=ids["boss"])
    client.delete(f"/company/operations/{ids['ops']}")
    who.current = principal(tenant=ids["tenant"], user=ids["ops"])
    assert client.get("/company/overview").status_code == 403
