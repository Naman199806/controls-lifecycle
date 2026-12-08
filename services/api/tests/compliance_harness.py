"""Shared fixtures for the brief-101 route tests: a real Postgres with RLS (STORE_TEST_DATABASE_URL), two
tenants, and a client for given routers. Skipped without a database."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]


def db_url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def migrated_engine():
    """Engine on a database with every migration applied (applies them when the schema is missing)."""
    from store import make_engine

    eng = make_engine(db_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.loto_record')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0035_audit.sql"]
            for f in files:
                sql = f.read_text(encoding="utf-8")
                if raw.execute("select 1 from pg_available_extensions where name = 'pgcrypto'").fetchone() is None:
                    sql = sql.replace('create extension if not exists "pgcrypto";', "")
                raw.execute(sql)
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    return eng


def make_tenants(engine, names=("Compliance A", "Compliance B")) -> list[tuple[str, str]]:
    out = []
    with engine.begin() as conn:
        for name in names:
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


def line_machine(engine, tenant: tuple[str, str], machine="Press 2"):
    from store import lines, machines, plants, tenant_session

    with tenant_session(engine, *tenant) as s:
        p = plants.create(s, f"P {uuid.uuid4().hex[:5]}")
        ln = lines.create(s, p.id, "Line 1")
        m = machines.create(s, ln.id, machine)
    return ln.id, m.id
