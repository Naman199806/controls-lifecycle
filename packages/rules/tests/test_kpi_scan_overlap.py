"""Brief 327: ``_scan`` looks only at the stops that overlap a period. It must give what looking at every stop gave."""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from rules import kpi

T0 = datetime(2026, 3, 2, tzinfo=timezone.utc)


def every_stop(ps, stops):
    """The scan as it was: every stop of the machine (and the line-wide ones) against every period."""
    out = []
    for p in ps:
        lo, hi = kpi._sec(p.start), kpi._sec(p.end)
        if hi <= lo:
            out.append(None)
            continue
        mine = [s for s in sorted(stops, key=kpi.Stop._key) if kpi._applies(s, p)]

        def cut(keep):
            return kpi._union(kpi._clip(((kpi._sec(s.start), kpi._sec(s.end)) for s in mine if keep(s)), lo, hi))

        excluded = cut(lambda s: not s.oee_loss)
        loss = kpi._subtract(cut(lambda s: s.oee_loss), excluded)
        unplanned = kpi._subtract(cut(lambda s: s.oee_loss and not s.planned), excluded)
        hit = [s for s in mine if s.end > p.start and s.start < p.end]
        out.append(kpi._PeriodScan(
            hi - lo, kpi._length(excluded), kpi._length(unplanned), kpi._length(loss) - kpi._length(unplanned),
            max(min(s.start for s in hit), p.start) if hit else None,
            min(max(s.end for s in hit), p.end) if hit else None))
    return out


def _when(r: random.Random) -> datetime:
    # whole quarter hours (so ends touch starts) with a fraction of a second now and then
    return T0 + timedelta(minutes=15 * r.randrange(0, 400), microseconds=r.choice((0, 0, 0, 500_000)))


def test_scan_matches_looking_at_every_stop():
    for seed in range(40):
        r = random.Random(seed)
        stops = []
        for i in range(r.randrange(0, 60)):
            a = _when(r)
            length = r.choice((0, 1, 15, 45, 600, 3000))          # zero-length, short, longer than many periods
            planned = r.random() < 0.3
            stops.append(kpi.Stop(line_id=r.choice(("L1", "L1", None, "L2")), machine_id=r.choice(("M1", "M2", None)),
                                  start=a, end=a + timedelta(minutes=length), planned=planned, reason_code=str(i),
                                  reason_text=None, oee_loss=r.choice((None, True, False)) if planned else None))
        periods = []
        for _ in range(80):
            a = _when(r)
            periods.append(kpi.Period(line_id=r.choice(("L1", None)), machine_id=r.choice(("M1", "M2", "M3", None)),
                                      shift=None, start=a, end=a + timedelta(minutes=r.choice((0, 15, 60, 480))),
                                      good=1, scrap=0, ideal_cycle_seconds=1.0))
        assert kpi._scan(periods, stops) == every_stop(periods, stops), f"seed {seed}"
