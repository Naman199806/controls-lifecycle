"""Brief 220: page and endpoint budgets with a year of data (plantsim.bigplant, measured by bigperf.py).

    BIG_PERF_DATABASE_URL=postgresql://.../perf_big BIG_PERF_SCALE=0.1 python -m pytest tests/perf/test_big_plant.py -q

A throwaway database: it is migrated and a company is written into it. Skipped without the variable, so the older
line-scale job (conftest.py, PERF_DATABASE_URL) is unchanged. Results: tests/perf/out/bigplant.md and .json.
A budget fails when it is exceeded by more than 20%.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from tests.perf import bigperf, gate

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "plantsim" / "src"))
OUT = Path(__file__).resolve().parent / "out"
RUNS = int(os.environ.get("BIG_PERF_RUNS", "20"))
RESULTS: list[dict] = []


@pytest.fixture(scope="module")
def client():
    url = os.environ.get("BIG_PERF_DATABASE_URL")
    if not url:
        pytest.skip("BIG_PERF_DATABASE_URL not set (the perf workflow runs this)")
    from plantsim.bigplant import BigSpec, seed_big
    from store import make_engine
    from tests.load.localdb import libpq_url, migrate, sqlalchemy_url

    migrate(url)
    big = seed_big(libpq_url(url), BigSpec(float(os.environ.get("BIG_PERF_SCALE", "1.0"))))
    engine = make_engine(sqlalchemy_url(url))
    c = bigperf.Client(engine, big)
    yield c
    c.close()
    engine.dispose()


@pytest.mark.parametrize("page", list(bigperf.PAGES))
def test_page_budget(client, page):
    r = bigperf.measure_median(client, page, RUNS)
    RESULTS.append(r)
    OUT.mkdir(exist_ok=True)
    (OUT / "bigplant.json").write_text(json.dumps(RESULTS, indent=1), encoding="utf-8")
    (OUT / "bigplant.md").write_text(bigperf.table(RESULTS, client.big.counts), encoding="utf-8")
    again: list[dict] = []                              # one more measurement of the page, shared by every near miss

    def remeasured() -> dict:
        if not again:
            again.append(bigperf.measure_median(client, page, RUNS))
        return again[0]

    limit = r["budget_ms"] * bigperf.TOLERANCE
    judged = gate.settle(f"{page} p95", r["p95_ms"], limit, again=lambda: remeasured()["p95_ms"])
    assert judged.ok, f"{judged}; budget {r['budget_ms']} ms (+20%)"
    call_limit = bigperf.CALL_BUDGET_MS * bigperf.TOLERANCE
    calls = [gate.settle(f"{page} {k} p95", v["p95_ms"], call_limit,
                         again=lambda k=k: remeasured()["endpoints"][k]["p95_ms"])
             for k, v in r["endpoints"].items() if v["list"]]
    slow = [str(c) for c in calls if not c.ok]
    assert not slow, f"{page}: list calls over {bigperf.CALL_BUDGET_MS} ms (+20%): {slow}"


# ---- faster, not different ----------------------------------------------------------------------

def _rows(client, path):
    return [x for p in client.all_pages(path) for x in client.get(p).json()["items"]]


def test_plant_devices_are_the_machines_devices(client):
    big = client.big
    plant = big.plant_ids[0]
    machines = [m for k, m in enumerate(big.machine_ids) if (k % 30) % 3 == 0]
    each = [d for m in machines for d in _rows(client, f"/machines/{m}/devices?limit=200")]
    together = _rows(client, f"/plants/{plant}/devices?limit=500")
    assert sorted(together, key=lambda d: d["id"]) == sorted(each, key=lambda d: d["id"])


def test_search_index_is_what_the_palette_used_to_collect(client):
    index = client.get("/search/index").json()
    assert index["plants"] == _rows(client, "/plants?limit=200")
    lines = [x for p in index["plants"] for x in _rows(client, f"/plants/{p['id']}/lines?limit=200")]
    assert index["lines"] == lines[:200]
    machines = [m for x in index["lines"] for m in _rows(client, f"/lines/{x['id']}/machines?limit=200")]
    assert index["machines"] == machines[:400]
    deep = [m["id"] for m in index["machines"][:40]]
    faults = {f["machine_id"]: f["items"] for f in index["faults"]}
    alarms = {a["machine_id"]: a["items"] for a in index["alarms"]}
    for m in deep:
        assert [d for d in index["devices"] if d["machine_id"] == m] == _rows(client, f"/machines/{m}/devices?limit=200")
        assert faults.get(m, []) == client.get(f"/machines/{m}/fault-codes").json()["items"]
        assert alarms.get(m, []) == client.get(f"/machines/{m}/hmi/alarm-maps?limit=500").json()["items"]
        orders = client.get(f"/machines/{m}/work-orders?limit=100").json()["items"]
        assert [w for w in index["work_orders"] if w["machine_id"] == m] == [w for w in orders if not w["closed_at"]]
