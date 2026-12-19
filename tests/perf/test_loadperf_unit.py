"""The gate's own logic (brief 274), no database."""
from __future__ import annotations

from tests.perf import loadperf


def _now(p95=100.0, queries=10, page_p95=500.0, page_queries=40):
    return {"routes": {"r": {"p50_ms": p95, "queries": queries}},
            "pages": [{"page": "pg", "p50_ms": page_p95, "queries": page_queries}]}


def test_same_numbers_pass():
    assert loadperf.compare(_now(), _now()) == []


def test_slower_by_more_than_25_percent_fails():
    bad = loadperf.compare(_now(p95=140.0), _now())
    assert len(bad) == 1 and "route r" in bad[0]
    assert loadperf.compare(_now(page_p95=700.0), _now())[0].startswith("page pg")


def test_small_routes_do_not_fail_on_jitter():
    assert loadperf.compare(_now(p95=18.0), _now(p95=10.0)) == []        # +80% but 8 ms


def test_more_queries_fail():
    assert "queries" in loadperf.compare(_now(queries=14), _now())[0]
    assert loadperf.compare(_now(queries=11), _now()) == []              # inside 25%
    assert "queries" in loadperf.compare(_now(page_queries=60), _now())[0]


def test_new_routes_are_not_compared():
    now = _now()
    now["routes"]["new"] = {"p50_ms": 9999.0, "queries": 999}
    assert loadperf.compare(now, _now()) == []


def test_n_plus_one_ignores_visibility_checks_and_counts_repeats():
    checks = [("select 1 from line where id = %(id)s", {})] * 20
    assert loadperf.n_plus_one(checks)[0] == 0
    rows = [("select id from device where machine_id = %(m)s", {})] * 12 + [("select 1", {})]
    assert loadperf.n_plus_one(rows)[0] == 12
