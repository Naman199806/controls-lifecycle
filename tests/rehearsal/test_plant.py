"""The schedule says what brief 345 asks for, and leaves every machine running at the end (so nothing is open when the
numbers are compared)."""
from __future__ import annotations

import plant as P


def test_the_plant_is_the_one_the_brief_asks_for():
    assert len(P.MACHINES) == 14 and len({m.name for m in P.MACHINES}) == 14
    assert all(m.name != m.misspelt for m in P.MACHINES)
    assert {P.CONNECTIONS[m.conn][0] for m in P.MACHINES} == {"opcua", "mqtt"}
    assert P.BEHIND[1].total_seconds() == 7 * 60
    assert [len(c) for c in P.CUTS.values()] == [1, 1, 2]


def test_the_short_drop_fits_the_servers_queue_and_the_long_one_does_not():
    (_, short), = P.CUTS["short"]
    (_, long_), = P.CUTS["long"]
    assert short < P.QUEUE_CAP < long_
    (a, first), (b, _) = P.CUTS["again"]
    assert 0 < b - (a + first) < 3                      # lost again before it has caught up


def test_stops_do_not_overlap_and_all_end_before_the_shift_does():
    for m in P.MACHINES:
        mine = sorted((s for s in P.STOPS if s.machine == m.key), key=lambda s: s.at)
        assert all(a.at + a.seconds < b.at for a, b in zip(mine, mine[1:]))
        assert all(s.at + s.seconds < P.SHIFT_S - 30 for s in mine)
        assert P.scheduled(m.key, P.SHIFT_S - 1) == (P.RUNNING, "")
    assert P.scheduled("M03", 60) == (P.FAULTED, "F12") and P.scheduled("M03", 260) == (P.RUNNING, "")
    assert all(not s.code or s.code in P.REASONS for s in P.STOPS)


def test_one_machine_is_clearly_holding_the_line_back_at_the_end():
    """Every other machine waits for product once, late: their active periods start over, the shrink wrapper's not."""
    waited = {s.machine for s in P.STOPS if s.state == P.IDLE and s.at >= 450}
    assert waited == {m.key for m in P.MACHINES} - {P.CONSTRAINT}
