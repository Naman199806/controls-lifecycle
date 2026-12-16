"""E2E (brief 234): the hub walks both hierarchies on real Postgres with row-level security.

An admin imports people (223) and gives a line its owner; the hub shows that line with its owner and department, and the
department with its line; a peer may not open the owner; another company sees none of it. Read-only toward plant systems.
Skips without STORE_TEST_DATABASE_URL (one fresh database per module).
"""
from __future__ import annotations

import os
import sys
import uuid
from dataclasses import replace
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
        if raw.execute("select to_regclass('public.org_position')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


CSV = """email,title,department,plant,manager_email,dotted_line,name
boss@x.example,Plant manager,plant_leadership,Akron,,,Boss
filler@x.example,Line lead,production,Akron,boss@x.example,,Filler lead
qual@x.example,Quality manager,quality,Akron,boss@x.example,,Qual
"""


def test_hub_links_lines_owners_and_departments_both_ways(engine, monkeypatch):
    from api.routes import org, plant_hub
    from v3_harness import make_client, principal

    ids = {k: str(uuid.uuid4()) for k in ("tenant", "other", "admin", "filler", "qual", "stranger", "plant", "line",
                                          "machine")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for k in ("tenant", "other"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[k], n=k)
        for k, tk, role in (("admin", "tenant", "owner"), ("filler", "tenant", "member"), ("qual", "tenant", "member"),
                            ("stranger", "other", "owner")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=ids[tk], u=ids[k], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=ids["tenant"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Filler')", l=ids["line"],
          t=ids["tenant"], p=ids["plant"])
        x("insert into machine (id, tenant_id, line_id, name) values (:m, :t, :l, 'Capper')", m=ids["machine"],
          t=ids["tenant"], l=ids["line"])

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(org, "get_engine", lambda: engine)
    client, who = make_client(org.router, plant_hub.router)

    def as_(user: str, email: str | None = None, tenant: str = "tenant"):
        who.current = replace(principal(tenant=ids[tenant], user=ids[user]), email=email)
        return client

    admin = as_("admin")
    assert admin.post("/org/import/apply", json={"csv": CSV}).status_code == 200
    for key in ("filler", "qual"):
        assert as_(key, f"{key}@x.example").get("/org").status_code == 200       # linked at first sign-in
    positions = {p["email"]: p["id"] for p in as_("admin").get("/org").json()["positions"]}
    put = client.put(f"/org/positions/{positions['filler@x.example']}/ownership",
                     json={"items": [{"kind": "line", "target_id": ids["line"]}]})
    assert put.status_code == 204, put.text

    got = as_("admin").get(f"/plant-hub?plant_id={ids['plant']}")
    assert got.status_code == 200, got.text
    hub = got.json()
    [line] = hub["lines"]
    assert line["machines"] == [{"id": ids["machine"], "name": "Capper"}]
    [owner] = line["owners"]
    assert (owner["user_id"], owner["department_key"], owner["can_open"]) == (ids["filler"], "production", True)
    production = next(d for d in hub["departments"] if d["key"] == "production")
    assert production["line_ids"] == [ids["line"]] and owner["department_id"] == production["id"]
    assert ids["plant"] in hub["goal_owner_ids"] and hub["current_plant_id"] == ids["plant"]

    peer = as_("qual").get("/plant-hub").json()
    assert peer["lines"][0]["owners"][0]["can_open"] is False

    other = as_("stranger", tenant="other")
    assert other.get("/plant-hub").json()["lines"] == []
    assert other.get(f"/plant-hub?plant_id={ids['plant']}").status_code == 404
