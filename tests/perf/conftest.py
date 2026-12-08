"""Perf fixtures (brief 111). Needs PERF_DATABASE_URL (a throwaway database you own; migrated and seeded here).

Skipped without it, so `pytest` on a laptop stays fast; CI runs this folder as its own job (see README.md).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "services" / "api" / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


@pytest.fixture(scope="session")
def engine():
    url = os.environ.get("PERF_DATABASE_URL")
    if not url:
        pytest.skip("PERF_DATABASE_URL not set (perf budgets run as their own CI job)")
    from store import make_engine
    from tests.load.localdb import migrate, sqlalchemy_url

    migrate(url)
    eng = make_engine(sqlalchemy_url(url))
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def fx(engine):
    from tests.perf.fixture import seed

    return seed(engine)
