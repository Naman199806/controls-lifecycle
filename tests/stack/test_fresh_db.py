"""fresh_database gives each DB test module an empty database of its own and drops it afterwards."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fresh_db import database_name, libpq, with_database  # noqa: E402


def test_names_and_urls():
    a, b = database_name("e2e_test_review-flow"), database_name("e2e_test_review-flow")
    assert a != b and a.startswith("t_e2e_test_review_flow_")
    assert with_database("postgresql+psycopg://u:p@h:5432/postgres?sslmode=disable", "x") == \
        "postgresql+psycopg://u:p@h:5432/x?sslmode=disable"
    assert libpq("postgresql+psycopg://u:p@h/db") == "postgresql://u:p@h/db"


def test_fresh_database_is_empty_isolated_and_dropped():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    import psycopg
    from fresh_db import fresh_database

    with fresh_database(url, "stack_selftest") as one, fresh_database(url, "stack_selftest") as two:
        assert one != two
        with psycopg.connect(libpq(one), autocommit=True) as c:
            c.execute("create table only_here (id int)")
        with psycopg.connect(libpq(two), autocommit=True) as c:
            assert c.execute("select to_regclass('public.only_here')").fetchone()[0] is None
        name = one.rsplit("/", 1)[1]
    with psycopg.connect(libpq(url), autocommit=True) as c:
        assert c.execute("select 1 from pg_database where datname = %s", (name,)).fetchone() is None
