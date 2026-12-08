"""Migration center routes (brief 105) on a real Postgres with RLS: projects, mapping templates, dry run,
import through the existing importers, parallel-run re-sync with reconciliation, phases and cut-over.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise. Files are synthetic.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
FX = REPO / "packages" / "parser" / "tests" / "migration" / "fixtures"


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
        if raw.execute("select to_regclass('public.migration_project')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0038 existed
                files = [REPO / "db" / "migrations" / "0038_migration_center.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Migration Tenant A", "Migration Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture(scope="module")
def scope(engine, tenants):
    from store import lines, plants, tenant_session

    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, f"Plant {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "Filler line 1")
    return {"plant": str(p.id), "line": str(ln.id)}


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import migration

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(migration.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1])
    return c, who


def upload(name: str, **fields):
    return {"files": {"file": (name, (FX / name).read_bytes(), "text/csv")}, "data": fields}


def new_project(c, scope, source="maximo", **kw):
    body = {"name": f"{source} pilot", "source": source, "scope": "line", "plant_id": scope["plant"],
            "line_id": scope["line"], **kw}
    r = c.post("/migration/projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_sources_cards(client):
    c, _ = client
    r = c.get("/migration/sources")
    assert r.status_code == 200
    items = {s["key"]: s for s in r.json()["items"]}
    assert items["sql_database"]["methods"] == ["read_only_sql"]
    assert all("never" in s["never"].lower() for s in items.values())


def test_project_validation(client, scope):
    c, _ = client
    assert c.post("/migration/projects", json={"name": "x", "source": "lotus_notes", "scope": "plant",
                                               "plant_id": scope["plant"]}).status_code == 422
    r = c.post("/migration/projects", json={"name": "x", "source": "maximo", "scope": "line",
                                            "plant_id": scope["plant"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "STORE_INVALID_INPUT"


def test_cmms_and_mes_line_pilot_end_to_end(client, scope):
    c, _ = client
    p = new_project(c, scope, "maximo")
    pid = p["id"]

    # detect: Maximo ASSET export, native importer profile
    r = c.post(f"/migration/projects/{pid}/detect", **upload("migration_maximo_assets.csv"))
    assert r.status_code == 200, r.text
    m = r.json()
    assert (m["entity"], m["importer_format"], m["missing"]) == ("assets", "maximo", [])
    assert m["column_map"]["external_id"] == "ASSETNUM" and m["template_version"] is None

    # save the mapping as the tenant's template (logs a map step)
    r = c.put("/migration/templates/maximo/assets", json={"column_map": m["column_map"], "project_id": pid})
    assert r.status_code == 200 and r.json()["version"] == 1
    r = c.post(f"/migration/projects/{pid}/detect", **upload("migration_maximo_assets.csv"))
    assert r.json()["template_version"] == 1 and set(r.json()["matched_by"].values()) == {"template"}

    # dry run: nothing written
    r = c.post(f"/migration/projects/{pid}/dry-run", **upload("migration_maximo_assets.csv"))
    assert r.status_code == 200, r.text
    d = r.json()["report"]
    assert (d["total_rows"], d["valid_rows"], d["will_create"], d["written"]) == (5, 4, 4, False)
    assert [x["row"] for x in d["rejected"]] == [6]
    assert {x["by"] for x in d["duplicates"]} == {"name", "serial"}
    assert r.json()["step"]["status"] == "warning"
    assert c.get("/migration/projects/" + pid).json()["counts"] == {}            # nothing imported yet

    # phase: cannot jump to parallel run before importing
    assert c.put(f"/migration/projects/{pid}/phase", json={"phase": "line_pilot"}).status_code == 200
    r = c.put(f"/migration/projects/{pid}/phase", json={"phase": "parallel_run"})
    assert r.status_code == 409

    # import assets through the existing asset importer
    r = c.post(f"/migration/projects/{pid}/import", **upload("migration_maximo_assets.csv"))
    assert r.status_code == 200, r.text
    imp = r.json()
    assert imp["import_kind"] == "assets" and imp["report"]["written"] is True
    assert imp["step"]["counts"]["created"] == 4

    # MES downtime for the same line: unmatched machine is reported, not guessed
    r = c.post(f"/migration/projects/{pid}/dry-run", **upload("migration_ignition_downtime.csv", entity="downtime"))
    assert r.status_code == 422                                          # Maximo does not provide downtime
    mes = new_project(c, scope, "ignition")
    r = c.post(f"/migration/projects/{mes['id']}/dry-run", **upload("migration_ignition_downtime.csv"))
    assert r.status_code == 200, r.text
    d = r.json()["report"]
    # "Capper press" is two machines now (FL1-CAP and FL1-CAP2, flagged as duplicates above): ambiguous, not guessed
    assert d["entity"] == "downtime" and [u["ref"] for u in d["unmatched"]] == ["Capper press", "Labeller 9"]
    assert "2 machines" in d["unmatched"][0]["reason"]
    assert d["valid_rows"] == 3 and len(d["rejected"]) == 1
    r = c.post(f"/migration/projects/{mes['id']}/import", **upload("migration_ignition_downtime.csv"))
    assert r.status_code == 200 and r.json()["import_kind"] == "kpis"

    # parallel run: re-sync the same export; reconciliation says nothing is missing, nothing duplicated
    assert c.put(f"/migration/projects/{pid}/phase", json={"phase": "parallel_run"}).status_code == 200
    r = c.post(f"/migration/projects/{mes['id']}/resync", **upload("migration_ignition_downtime.csv"))
    assert r.status_code == 200, r.text
    rs = r.json()
    assert rs["before"]["in_sync"] is True and rs["after"]["matched"] == 3 and rs["after"]["missing"] == []

    r = c.post(f"/migration/projects/{pid}/resync", **upload("migration_maximo_assets.csv"))
    assert r.status_code == 200, r.text
    rs = r.json()
    assert rs["after"]["in_sync"] and rs["after"]["ours_count"] == 4 and rs["after"]["only_in_ours"] == 0

    # progress
    prog = c.get(f"/migration/projects/{pid}").json()
    assert prog["project"]["phase"] == "parallel_run"
    assert [x["state"] for x in prog["phases"]] == ["done", "done", "current", "next", "later"]
    assert prog["steps_done"]["import"] == 1 and prog["steps_done"]["resync"] == 1
    assert prog["counts"]["assets"]["valid_rows"] == 4
    assert {(i["entity"], i["kind"]) for i in prog["open_issues"]} >= {("assets", "rejected_rows")}
    assert "watched folder" in prog["resync_how"]
    steps = c.get(f"/migration/projects/{pid}/steps").json()["items"]
    assert {s["kind"] for s in steps} >= {"map", "dry_run", "import", "resync", "phase"}

    # cut-over checklist (optional, customer decides)
    r = c.put(f"/migration/projects/{pid}/cutover",
              json={"move_first": ["troubleshooting", "shift_report"], "stays_in_source": ["work_order_execution"],
                    "sign_off": True})
    assert r.status_code == 200 and r.json()["cutover"]["signed_off_by"]
    assert c.put(f"/migration/projects/{pid}/cutover", json={"move_first": ["delete_maximo"]}).status_code == 422


def test_bad_mapping_is_a_failed_step_with_missing_fields(client, scope):
    c, _ = client
    p = new_project(c, scope, "spreadsheet")
    bad = json.dumps({"external_id": "", "description": "Machine"})
    r = c.post(f"/migration/projects/{p['id']}/dry-run",
               **upload("migration_spreadsheet_assets.csv", entity="assets", column_map=bad))
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_MIGRATION_INVALID"
    steps = c.get(f"/migration/projects/{p['id']}/steps").json()["items"]
    assert steps[0]["status"] == "failed" and steps[0]["report"]["missing"]
    assert c.put("/migration/templates/spreadsheet/assets", json={"column_map": {"colour": "x"}}).status_code == 422
    assert c.put("/migration/templates/maximo/downtime", json={"column_map": {}}).status_code == 422
    r = c.post(f"/migration/projects/{p['id']}/dry-run",
               files={"file": ("x.L5X", b"<x/>", "application/xml")})
    assert r.status_code == 415


def test_historian_is_dry_run_only_here(client, scope):
    c, _ = client
    p = new_project(c, scope, "pi")
    r = c.post(f"/migration/projects/{p['id']}/dry-run", **upload("migration_pi_process.csv"))
    assert r.status_code == 200 and r.json()["report"]["importable"] is False
    assert r.json()["report"]["counts"] == {"parameters": 1, "samples": 2}
    assert c.post(f"/migration/projects/{p['id']}/import", **upload("migration_pi_process.csv")).status_code == 422


def test_rls_other_tenant_sees_nothing(client, scope, tenants):
    from v3_harness import principal

    c, who = client
    p = new_project(c, scope, "fiix")
    c.put("/migration/templates/fiix/assets", json={"column_map": {"external_id": "Code"}})
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    assert c.get(f"/migration/projects/{p['id']}").status_code == 404
    assert c.get(f"/migration/projects/{p['id']}/steps").status_code == 404
    assert all(x["id"] != p["id"] for x in c.get("/migration/projects").json()["items"])
    assert c.get("/migration/templates?source=fiix").json()["items"] == []
    assert c.post(f"/migration/projects/{p['id']}/dry-run", **upload("migration_fiix_assets.csv")).status_code == 404
    assert c.put(f"/migration/projects/{p['id']}/phase", json={"phase": "line_pilot"}).status_code == 404
