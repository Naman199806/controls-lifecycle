"""E2E (brief 323): the migration that starts new companies with AI off leaves existing companies as they were.

Every migration before 0323 is applied, companies are made as they were then, and 0323 runs over them. Needs a fresh,
empty database. Synthetic sample data only.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
NEW = "0323_ai_off_for_new_companies.sql"

pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")


def test_existing_companies_keep_their_setting_and_new_ones_start_off():
    from store import make_engine

    url = os.environ["STORE_TEST_DATABASE_URL"]
    engine = make_engine("postgresql+psycopg://" + url.split("://", 1)[1])
    files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
    at = [f.name for f in files].index(NEW)

    def apply(conn, paths):
        for f in paths:
            conn.connection.driver_connection.execute(f.read_text(encoding="utf-8"))

    def company(conn, name):
        return conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()

    try:
        with engine.begin() as conn:
            raw = conn.connection.driver_connection
            assert raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None, "needs an empty database"
            apply(conn, [ROOT / "infra" / "migrate" / "supabase_shim.sql", *files[:at]])
            never_asked = company(conn, "Sample never touched the switch")
            turned_off = company(conn, "Sample turned it off")
            conn.execute(text("insert into tenant_ai_setting (tenant_id, ai_off) values (:t, true)"), {"t": turned_off})
            apply(conn, files[at:])
            new = company(conn, "Sample made after")
            got = dict(conn.execute(text("select tenant_id, ai_off from tenant_ai_setting")).all())
        assert got == {never_asked: False, turned_off: True, new: True}
    finally:
        engine.dispose()
