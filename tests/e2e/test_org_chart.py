"""E2E (brief 223): the org chart on real Postgres with row-level security.

An admin imports a CSV, then people see exactly their own reporting line; a line owner gets a dotted-line slice; a move
takes the subtree along and loops are refused; history is kept; someone added by email is linked when they sign in; a
member cannot write; a second tenant sees nothing. Read-only toward plant systems. Skips without
STORE_TEST_DATABASE_URL (one fresh database per module).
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
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0223_org.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


CSV = """email,title,department,plant,manager_email,dotted_line,name
boss@x.example,Plant manager,plant_leadership,Akron,,,Boss
maint@x.example,Maintenance manager,maintenance,Akron,boss@x.example,,Maint
tech@x.example,Technician,maintenance,Akron,maint@x.example,line:Filler,Tech
qual@x.example,Quality manager,quality,Akron,boss@x.example,,Qual
filler@x.example,Line lead,production,Akron,boss@x.example,,Filler lead
"""


def test_org_chart_import_visibility_moves_and_isolation(engine, monkeypatch):
    from api.routes import org as routes
    from v3_harness import make_client, principal

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "other", "admin", "maint", "tech", "qual", "filler", "stranger", "plant",
                              "line")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for k in ("tenant", "other"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[k], n=k)
        for k, tk, role in (("admin", "tenant", "owner"), ("maint", "tenant", "member"), ("tech", "tenant", "member"),
                            ("qual", "tenant", "member"), ("filler", "tenant", "member"), ("stranger", "other", "owner")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=ids[tk], u=ids[k], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=ids["tenant"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Filler')", l=ids["line"],
          t=ids["tenant"], p=ids["plant"])

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    client, who = make_client(routes.router)

    def as_(user: str, email: str | None = None, tenant: str = "tenant"):
        who.current = replace(principal(tenant=ids[tenant], user=ids[user]), email=email)
        return client

    admin = as_("admin")
    assert admin.post("/org/import/preview", json={"csv": CSV}).json()["ok"] is True
    assert admin.get("/org").json()["positions"] == []                                  # a preview writes nothing
    done = admin.post("/org/import/apply", json={"csv": CSV})
    assert done.status_code == 200, done.text
    assert done.json() == {"created": 5, "updated": 0}
    assert admin.post("/org/import/apply", json={"csv": CSV}).json() == {"created": 0, "updated": 5}

    # everyone added by email is linked to their account when they first sign in
    for key in ("maint", "tech", "qual", "filler"):
        assert as_(key, f"{key}@x.example").get("/org").status_code == 200
    by_email = {p["email"]: p for p in as_("admin").get("/org").json()["positions"]}
    assert by_email["tech@x.example"]["user_id"] == ids["tech"] and by_email["tech@x.example"]["joined"] is True
    pos = {e.split("@")[0]: p["id"] for e, p in by_email.items()}

    mine = as_("maint").get("/org").json()
    assert {p["user_id"] for p in mine["positions"]} == {ids["maint"], ids["tech"]}
    assert client.get(f"/org/people/{ids['qual']}").status_code == 404                  # a peer
    assert as_("tech").get(f"/org/people/{ids['maint']}").status_code == 404            # above
    assert client.get("/org/health").status_code == 403

    admin = as_("admin")
    put = admin.put(f"/org/positions/{pos['filler']}/ownership",
                    json={"items": [{"kind": "line", "target_id": ids["line"]}]})
    assert put.status_code == 204, put.text
    assert admin.get("/org/health").json()["lines_without_owner"] == []
    slice_ = as_("filler").get(f"/org/people/{ids['tech']}").json()
    assert slice_["scope"] == "slice" and [d["label"] for d in slice_["dotted_lines"]] == ["Filler"]
    assert client.get(f"/org/people/{ids['tech']}/history").status_code == 404

    # moves: the subtree comes along, loops are refused, history is kept
    admin = as_("admin")
    loop = admin.post(f"/org/positions/{pos['boss']}/move", json={"reports_to_position_id": pos["tech"]})
    assert loop.status_code == 422, loop.text
    moved = admin.post(f"/org/positions/{pos['maint']}/move", json={"reports_to_position_id": pos["qual"]})
    assert moved.status_code == 204, moved.text
    seen = {p["user_id"] for p in as_("qual").get("/org").json()["positions"]}
    assert seen == {ids["qual"], ids["maint"], ids["tech"]}
    history = as_("admin").get(f"/org/people/{ids['maint']}/history").json()["items"]
    assert [h["manager_name"] for h in history] == ["Qual", "Boss"] and history[0]["ended_at"] is None

    renamed = as_("admin").put("/org/departments/quality", json={"name": "Quality and EHS"})
    assert renamed.status_code == 200, renamed.text
    assert as_("admin").delete(f"/org/positions/{pos['maint']}").status_code == 204
    assert client.get(f"/org/people/{ids['tech']}").json()["manager_name"] == "Qual"    # reports moved up

    # a member cannot write, even past the route check (RLS and the store both refuse)
    refused = as_("tech").post("/org/positions", json={"title": "Self-made boss"})
    assert refused.status_code == 403, refused.text

    other = as_("stranger", tenant="other").get("/org").json()
    assert other["positions"] == [] and other["targets"]["lines"] == []
