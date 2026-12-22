"""Brief 320.4: median of several runs; one retry only for a near miss; both printed; budgets unchanged."""
from tests.perf import gate


def runs(*values):
    it = iter(values)
    return lambda: next(it)


def test_the_value_is_the_median_of_several_runs():
    assert gate.median_of(runs(100, 900, 120)) == 120


def test_under_the_limit_is_not_retried():
    log = []
    r = gate.settle("a", 90, 100, again=runs(), log=log.append)
    assert r.ok and r.retry is None and log == []


def test_a_near_miss_is_retried_once_and_both_are_printed():
    log = []
    r = gate.settle("a", 110, 100, again=runs(95), log=log.append)
    assert r.ok and (r.first, r.retry) == (110, 95)
    assert "110" in log[0] and "95" in log[0] and "100" in log[0]


def test_a_retry_that_is_still_over_fails():
    r = gate.settle("a", 110, 100, again=runs(101), log=lambda m: None)
    assert not r.ok


def test_far_over_the_limit_fails_at_once():
    r = gate.settle("a", 121, 100, again=runs(), log=lambda m: None)
    assert not r.ok and r.retry is None


def test_exactly_20_percent_over_is_still_near():
    assert gate.settle("a", 120, 100, again=runs(99), log=lambda m: None).ok
