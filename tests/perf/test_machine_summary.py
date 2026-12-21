"""Brief 309: the machine card answers with p95 under 150 ms on the 274 load seed, uncached.

    LOAD_PERF_DATABASE_URL=postgresql://.../perf_card LOAD_PERF_SCALE=0.1 python -m pytest tests/perf/test_machine_summary.py -q -s

A throwaway database. Skipped without the variable. The 5 s answer cache is cleared before every request, so this
measures the reads themselves, for the widest role (every section), over many different machines. Who the caller is
(their place in the access matrix) stays cached, as when one person hovers along a line."""
from __future__ import annotations

import os
import time

import pytest

TARGET_P95_MS = 150
REQUESTS = 60


@pytest.fixture(scope="module")
def client():
    url = os.environ.get("LOAD_PERF_DATABASE_URL")
    if not url:
        pytest.skip("LOAD_PERF_DATABASE_URL not set")
    from store import make_engine
    from tests.load.localdb import libpq_url, migrate, sqlalchemy_url
    from tests.perf.bigperf import Client
    from tests.perf.loadseed import LoadSpec, seed_load

    migrate(url)
    big = seed_load(libpq_url(url), LoadSpec(float(os.environ.get("LOAD_PERF_SCALE", "0.1"))))
    engine = make_engine(sqlalchemy_url(url))
    c = Client(engine, big)
    yield c
    c.close()
    engine.dispose()


@pytest.mark.parametrize("part", ["first", "later"])
def test_machine_card_p95_under_150_ms(client, part):
    from api.routes.machine_summary import cache

    ids = client.big.machine_ids
    step = max(1, len(ids) // REQUESTS)
    client.get(f"/machines/{ids[0]}/summary?for=card&part={part}")          # warm the connection pool and imports
    times = []
    for machine_id in ids[::step][:REQUESTS]:
        cache.clear()
        start = time.perf_counter()
        client.get(f"/machines/{machine_id}/summary?for=card&part={part}")
        times.append((time.perf_counter() - start) * 1000)
    times.sort()
    p95 = times[int(len(times) * 0.95) - 1]
    print(f"machine card {part}: p50 {times[len(times) // 2]:.0f} ms, p95 {p95:.0f} ms over {len(times)} machines")
    assert p95 < TARGET_P95_MS, f"{part}: p95 {p95:.0f} ms"
