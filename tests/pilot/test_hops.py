"""The dry run's own bookkeeping: durations, plain-words failures, and what a broken hop does to the hops after it."""
from __future__ import annotations

import json

import pytest

from hops import FAILED, NOT_RUN, PASSED, SKIPPED, DryRun, Hop, HopFailure, HopSkipped

PLAN = [("a", "Install"), ("b", "Map tags"), ("c", "Stream 30 days"), ("d", "Sign off")]


class Ticker:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def spend(self, s):
        self.t += s


def run_with(*bodies):
    clock = Ticker()
    run = DryRun(PLAN, clock=clock)
    for key, fn in zip(["a", "b", "c", "d"], bodies):
        run.step(key, lambda h, fn=fn: (clock.spend(fn.cost if hasattr(fn, "cost") else 1), fn(h)))
    return run


def ok(h): h.note("fine")


def test_a_clean_run_passes_and_adds_up_the_time():
    run = run_with(ok, ok, ok, ok)
    assert run.ok and [h.status for h in run.hops.values()] == [PASSED] * 4
    assert run.total_seconds == 4 and run.to_json()["within_budget"]


def test_the_first_failure_is_named_and_everything_after_it_is_not_run():
    def broken(h: Hop):
        h.expect(False, "the collector could not reach the API with the key it was given.")

    run = run_with(ok, broken, ok, ok)
    b = run.hops["b"]
    assert not run.ok and b.status == FAILED and "could not reach the API" in b.problem and b.where.startswith("test_hops.py:")
    assert [run.hops[k].status for k in "cd"] == [NOT_RUN, NOT_RUN]
    assert "'Map tags' hop broke first" in run.hops["c"].problem and run.hops["d"].problem == run.hops["c"].problem


def test_a_crash_is_a_failed_hop_in_plain_words_not_a_silent_pass():
    def crash(h): raise KeyError("role")

    run = run_with(ok, crash, ok, ok)
    assert run.hops["b"].status == FAILED and "crashed" in run.hops["b"].problem and "KeyError" in run.hops["b"].problem


def test_a_skipped_hop_does_not_block_the_next_ones_but_says_why():
    def later(h): raise HopSkipped("284 (live numbers) is not merged yet")

    run = run_with(ok, later, ok, ok)
    assert run.hops["b"].status == SKIPPED and run.ok and run.hops["c"].status == PASSED
    assert "not merged yet" in run.to_markdown()


def test_numbers_that_differ_fail_with_both_values_and_agreeing_ones_are_listed():
    h = Hop("x", "X")
    h.agree("OEE of week 1", 0.8123, 0.8124, digits=3, a_name="rules", b_name="the page")
    with pytest.raises(HopFailure, match="rules says 81.2 but the page says 81.7"):
        h.agree("availability", 81.2, 81.7, a_name="rules", b_name="the page")
    assert [n["agree"] for n in h.numbers] == [True, False]


def test_nothing_lost_and_nothing_twice():
    h = Hop("x", "X")
    h.no_loss("samples", 100, 100)
    with pytest.raises(HopFailure, match="12 of 100 samples never reached"):
        h.no_loss("samples", 100, 88)
    with pytest.raises(HopFailure, match="stored twice"):
        h.no_loss("samples", 100, 100, duplicates=3)


def test_the_summary_has_one_row_per_hop_a_budget_line_and_the_simulated_label(tmp_path):
    run = run_with(ok, ok, ok, ok)
    md, js = run.write(tmp_path)
    text = md.read_text(encoding="utf-8")
    assert "SIMULATED DRY RUN" in text and "of a 20 minute budget" in text
    assert text.count("| pass |") == 4
    assert json.loads(js.read_text(encoding="utf-8"))["ok"] is True


def test_over_budget_is_called_out():
    def slow(h): ...
    slow.cost = 21 * 60
    run = run_with(ok, ok, ok, slow)
    assert "**over budget**" in run.to_markdown() and not run.to_json()["within_budget"]
