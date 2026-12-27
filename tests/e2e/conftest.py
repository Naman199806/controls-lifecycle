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

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "api" / "tests"))
from downtime_fake import _downtime_reads_the_faked_stop_log  # noqa: E402,F401 - brief 357, autouse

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


@pytest.fixture(scope="module", autouse=True)
def _no_engine_left_over(_fresh_database_per_module):
    """The app caches its settings and one engine per process (brief 336, seen in 329). A module that loaded the app
    left later modules talking to its dropped database. Forget both around every module, and undo a module (or a
    script it ran) replacing ``api.db.get_engine`` or ``DATABASE_URL`` for good."""
    try:
        from api import db
        from api.core.settings import get_settings
    except ImportError:            # a run without the API installed has nothing cached
        yield
        return
    get_engine, url = db.get_engine, os.environ.get("DATABASE_URL")

    def forget() -> None:
        get_settings.cache_clear()
        db._engine_for.cache_clear()

    forget()
    try:
        yield
    finally:
        db.get_engine = get_engine
        if url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = url
        forget()
