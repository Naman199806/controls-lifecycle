"""Pilot dry run setup (brief 285): import paths, and one fresh Postgres database per module when a server is given.

Same rule as tests/e2e/conftest.py: with STORE_TEST_DATABASE_URL set, the module gets its own empty database, dropped
afterwards. Without it, the hops that need a database report "skipped" in the summary; they are never silently green.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "tests" / "stack", ROOT / "tests" / "pilot", ROOT / "services" / "api" / "tests",
          ROOT / "services" / "collector" / "tests" / "sources" / "plc"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fresh_db import fresh_database  # noqa: E402

_BASE_URL = os.environ.get("STORE_TEST_DATABASE_URL", "")


@pytest.fixture(scope="module", autouse=True)
def _fresh_database_per_module(request):
    if not _BASE_URL or os.environ.get("STORE_TEST_SHARED_DB") == "1":
        yield
        return
    with fresh_database(_BASE_URL, "pilot_" + request.module.__name__.rsplit(".", 1)[-1]) as url:
        os.environ["STORE_TEST_DATABASE_URL"] = url
        try:
            yield
        finally:
            os.environ["STORE_TEST_DATABASE_URL"] = _BASE_URL

# brief 357: the dry run drives the API over a fake store, so the downtime read is faked from it too
from downtime_fake import _downtime_reads_the_faked_stop_log  # noqa: E402,F401 - autouse
