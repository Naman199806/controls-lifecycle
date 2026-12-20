"""The collector's streaming normaliser and the server's guards are two copies of one fixed rule set (the collector may not import
``rules``). They must give the same counted parts on the same readings, including on the faulted streams."""
import random
from datetime import datetime, timedelta, timezone

import pytest
from collector.normalize import Normaliser, TagNorm
from rules.ingest_guards import CounterRule, Reading, normalise_counter

from plantsim.faults import MODES, apply_fault

T0 = datetime(2026, 3, 10, 6, tzinfo=timezone.utc)


def both(values, bits=None, mps=None):
    rs = [Reading(T0 + timedelta(seconds=30 * i), v) for i, v in enumerate(values)]
    a = [s.delta for s in normalise_counter(rs, CounterRule(bits=bits, max_per_second=mps))]
    n = Normaliser({"c": TagNorm("c", counter=True, bits=bits, max_per_second=mps)})
    outs = [n.feed("c", r.ts, r.value) for r in rs]
    return a, [o.delta for o in outs[1:]]


def test_random_counter_sequences_agree():
    rnd = random.Random(11)
    for _ in range(200):
        vals = [rnd.choice([0, 3, 40, 900, 1000, 65_535, 65_000, 2**32 - 1, 70_000, 12]) for _ in range(12)]
        a, b = both(vals)
        assert a == b, vals
        assert all(d >= 0 for d in a)


@pytest.mark.parametrize("name", sorted(MODES))
def test_faulted_streams_agree(name):
    fr = apply_fault(name)
    vals = [r.value for r in sorted(fr.streams["GoodCount"], key=lambda r: r.ts) if r.value is not None]
    a, b = both(vals, bits=fr.bits, mps=fr.truth.spec.rate_per_min / 60)
    assert a == b
