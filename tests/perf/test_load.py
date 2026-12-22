"""Brief 274: fast under load. 40 lines, 400 machines, a year of stops, 20k tickets, 200 people.

    LOAD_PERF_DATABASE_URL=postgresql://.../perf_load LOAD_PERF_SCALE=0.1 python -m pytest tests/perf/test_load.py -q

A throwaway database (it is migrated and a company is written into it). Skipped without the variable. Local runs use
a small scale (0.1 = 42 days); CI runs the gate on a smaller seed (see .github/workflows/perf-load.yml) and the full
seed on a schedule. Results: tests/perf/out/load.json and load.md.

* targets: every route's p95 under 300 ms, every page under 2 s (server share, as in brief 220);
* the gate: median time or query count worse than ``tests/perf/baseline.json`` by more than 25% fails;
* no route runs one statement shape 8+ times in one request (N+1).

Refresh the baseline after an honest change:  LOAD_PERF_UPDATE_BASELINE=1 (same database and scale as CI).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.perf import bigperf, gate, loadperf

OUT = Path(__file__).resolve().parent / "out"
BASELINE = Path(__file__).resolve().parent / "baseline.json"


def _scale() -> float:
    return float(os.environ.get("LOAD_PERF_SCALE", "0.1"))


@pytest.fixture(scope="module")
def client():
    url = os.environ.get("LOAD_PERF_DATABASE_URL")
    if not url:
        pytest.skip("LOAD_PERF_DATABASE_URL not set (the perf-load workflow runs this)")
    from store import make_engine
    from tests.load.localdb import libpq_url, migrate, sqlalchemy_url
    from tests.perf.bigperf import Client
    from tests.perf.loadseed import LoadSpec, seed_load

    migrate(url)
    big = seed_load(libpq_url(url), LoadSpec(_scale()))
    engine = make_engine(sqlalchemy_url(url))
    c = Client(engine, big)
    yield c
    c.close()
    engine.dispose()


@pytest.fixture(scope="module")
def result(client):
    runs = _runs()
    now = {"counts": client.big.counts, "scale": _scale(), "routes": loadperf.measure_routes(client, runs),
           "pages": loadperf.slim_pages(loadperf.measure_pages(client, max(5, runs // 2)))}
    OUT.mkdir(exist_ok=True)
    (OUT / "load.json").write_text(json.dumps(now, indent=1), encoding="utf-8")
    (OUT / "load.md").write_text(loadperf.report(now), encoding="utf-8")
    if os.environ.get("LOAD_PERF_UPDATE_BASELINE"):
        keep = {"scale": now["scale"],
                "routes": {k: {"p50_ms": v["p50_ms"], "queries": v["queries"]} for k, v in now["routes"].items()},
                "pages": [{k: r[k] for k in ("page", "p50_ms", "queries")} for r in now["pages"]]}
        BASELINE.write_text(json.dumps(keep, indent=1) + "\n", encoding="utf-8")
    return now


def _runs() -> int:
    return int(os.environ.get("LOAD_PERF_RUNS", "20"))


def _again(client, kind: str, name: str, key: str) -> float:
    """Measure one route or page once more."""
    if kind == "route":
        return loadperf.timed(client, loadperf.routes(client)[name], _runs())[key]
    return bigperf.measure_median(client, name, max(5, _runs() // 2))[key]


def test_routes_p95_under_300_ms(client, result):
    limit = loadperf.API_P95_TARGET_MS * loadperf.TOLERANCE
    judged = [gate.settle(f"route {k} p95", v["p95_ms"], limit, again=lambda k=k: _again(client, "route", k, "p95_ms"))
              for k, v in result["routes"].items()]
    slow = [str(j) for j in judged if not j.ok]
    assert not slow, f"routes over {loadperf.API_P95_TARGET_MS} ms p95: {slow}"


def test_pages_under_2_s(client, result):
    limit = loadperf.PAGE_TARGET_MS * loadperf.TOLERANCE
    judged = [gate.settle(f"page {r['page']} p95", r["p95_ms"], limit,
                          again=lambda r=r: _again(client, "page", r["page"], "p95_ms")) for r in result["pages"]]
    slow = [str(j) for j in judged if not j.ok]
    assert not slow, f"pages over {loadperf.PAGE_TARGET_MS} ms: {slow}"


def test_no_route_runs_n_plus_one(result):
    bad = {k: (v["repeat"], v["repeated_shape"]) for k, v in result["routes"].items() if v["n_plus_one"]}
    assert not bad, f"one statement run {loadperf.N_PLUS_ONE}+ times in one request: {bad}"


def test_no_regression_against_baseline(client, result):
    if not BASELINE.exists():
        pytest.skip("no tests/perf/baseline.json yet")
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    if baseline.get("scale") != result["scale"]:
        pytest.skip(f"baseline is for scale {baseline.get('scale')}, this run is {result['scale']}")
    bad = loadperf.compare(result, baseline, again=lambda kind, name: _again(client, kind, name, "p50_ms"))
    assert not bad, "worse than baseline by more than 25%:\n" + "\n".join(bad)


# ---- faster, not different -----------------------------------------------------------------------

def _rows(client, path):
    return [x for p in client.all_pages(path) for x in client.get(p).json()["items"]]


def test_search_index_machines_and_faults_are_what_the_per_item_calls_gave(client):
    index = client.get("/search/index").json()
    lines = index["lines"]
    machines = [m for x in lines for m in _rows(client, f"/lines/{x['id']}/machines?limit=200")]
    assert index["machines"] == machines[:400]
    faults = {f["machine_id"]: f["items"] for f in index["faults"]}
    for m in [m["id"] for m in index["machines"][:40]]:
        assert faults.get(m, []) == client.get(f"/machines/{m}/fault-codes").json()["items"]


def test_part_swap_orders_are_what_the_per_machine_loop_found(client):
    from store import search_index as bulk, tenant_session, work_orders
    from datetime import datetime, timedelta, timezone

    big = client.big
    lo, hi = datetime.now(timezone.utc) - timedelta(days=60), datetime.now(timezone.utc) + timedelta(days=1)
    with tenant_session(client.engine, big.tenant_id, big.user_id) as s:
        ids = [__import__("uuid").UUID(m) for m in big.machine_ids[:40]]
        old = []
        for m in ids:
            cursor = None
            while True:
                page = work_orders.list_by_machine(s, m, cursor=cursor, limit=200)
                old += [o.id for o in page.items
                        if o.raw_part_ref and lo <= (o.closed_at or o.opened_at) < hi]
                cursor = page.next_cursor
                if not cursor:
                    break
        new = [o.id for o in bulk.part_orders_for_machines(s, ids, lo, hi)]
    assert sorted(old) == sorted(new)
    assert new, "the seed has part orders to compare"


# ---- brief 327: the four slow routes -------------------------------------------------------------

COCKPIT_MAX_QUERIES = 45       # it was 56 to 58; a new card that needs more has to say so here


def test_cockpit_queries_are_capped(result):
    assert result["routes"]["cockpit"]["queries"] <= COCKPIT_MAX_QUERIES, result["routes"]["cockpit"]["queries"]


def test_slim_production_rows_are_the_same_rows_field_by_field(client):
    """The KPI, cockpit and weekly review reads load fewer columns than ``runs_for_line``: same rows, same order,
    same values."""
    from datetime import datetime, timedelta, timezone
    from uuid import UUID

    from store import kpis, tenant_session

    big = client.big
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=15)
    fields = ("line_id", "machine_id", "shift", "started_at", "ended_at", "good", "scrap", "ideal_cycle_seconds",
              "source_file", "source_row")
    with tenant_session(client.engine, big.tenant_id, big.user_id) as s:
        for line in (UUID(big.line_ids[0]), UUID(big.line_ids[-1])):
            old = kpis.runs_for_line(s, line, start, end)
            assert old, "the seed has production rows to compare"
            new = kpis.period_rows(s, line, start, end)
            text_ids = {"line_id", "machine_id"}                       # text in the slim rows, UUID in the full ones
            assert [[getattr(r, f) for f in fields] for r in new] == \
                [[str(getattr(r, f)) if f in text_ids and getattr(r, f) else getattr(r, f) for f in fields] for r in old]
            first: dict = {}
            count: dict = {}
            for r in old:
                key = (r.started_at.astimezone(timezone.utc).date(), r.shift)
                count[key] = count.get(key, 0) + 1
                if key not in first or (r.started_at, r.id) < (first[key].started_at, first[key].id):
                    first[key] = r
            want = sorted((r.started_at, r.id, r.shift, count[k]) for k, r in first.items())
            assert [(r.started_at, r.id, r.shift, r.runs) for r in kpis.run_starts(s, line, start, end)] == want
