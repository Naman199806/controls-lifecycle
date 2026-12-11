"""Shared e2e setup: one fresh Postgres database per test module (brief 166).

When ``STORE_TEST_DATABASE_URL`` is set (CI's e2e job, or a local server: docs/runbooks/real-stack-tests.md),
every test module gets its own empty database on that server, created before the module's fixtures run and
dropped afterwards. ``STORE_TEST_DATABASE_URL`` points at it for the module's lifetime, so each module's own
``engine`` fixture applies the shim and ``db/migrations`` to a clean database. This removes the shared-database
pollution (DuplicateTable, leftover rows, half-migrated schemas) that made DB modules pass only on a fresh server.

Without the variable nothing changes: DB modules skip or use a testcontainer as before.
``STORE_TEST_SHARED_DB=1`` opts out and runs every module against the given database itself.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stack"))
from fresh_db import fresh_database  # noqa: E402

_BASE_URL = os.environ.get("STORE_TEST_DATABASE_URL", "")


@pytest.fixture(scope="module", autouse=True)
def _fresh_database_per_module(request):
    if not _BASE_URL or os.environ.get("STORE_TEST_SHARED_DB") == "1":
        yield
        return
    with fresh_database(_BASE_URL, "e2e_" + request.module.__name__.rsplit(".", 1)[-1]) as url:
        os.environ["STORE_TEST_DATABASE_URL"] = url
        try:
            yield
        finally:
            os.environ["STORE_TEST_DATABASE_URL"] = _BASE_URL
