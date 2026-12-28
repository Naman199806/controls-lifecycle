"""Brief 368 in the weekly rehearsal: the two cases that a guess from outside got wrong."""
from __future__ import annotations

import random

import pytest

from silence import env, picture, run, stops_of  # noqa: F401 - env is a fixture


def test_internet_down_over_a_full_hour_while_the_pc_reads_a_stopped_line(env, monkeypatch, tmp_path):
    cid, kpis, conns = run(env, monkeypatch, tmp_path, minutes=90, stops=[(40, 80)], internet=[(55, 65)])
    assert stops_of(cid, kpis) == [(40, 80)]                  # one stop, not cut at the outage
    assert all("not read" not in m for m in picture(cid, kpis, conns, 90))


def test_the_pc_was_off_and_came_back(env, monkeypatch, tmp_path):
    cid, kpis, conns = run(env, monkeypatch, tmp_path, minutes=150, stops=[(20, 140)], power=[(40, 100)])
    first, again = stops_of(cid, kpis)
    assert first[0] == 20 and 39 <= first[1] <= 40            # ends where reading ended, at most a minute early
    assert 100 <= again[0] <= 101 and again[1] == 140         # a new stop from the first reading
    said = picture(cid, kpis, conns, 150)
    assert all(said[m] == {"not read"} for m in range(41, 99))     # nobody read: not stopped, not running


def day(seed: int, minutes: int):
    """A generated day: stops, then outages, power cuts, restarts and a source that goes away, none of the last
    three on top of each other."""
    rng = random.Random(seed)
    stops, when = [], 15
    while when < minutes - 30:
        long = rng.randint(4, 45)
        stops.append((when, min(when + long, minutes - 10)))
        when += long + rng.randint(6, 40)
    away = {"internet": [], "power": [], "restarts": [], "source": []}
    when = 25
    while when < minutes - 45:
        what = rng.choice(list(away))
        long = rng.randint(2, 6) if what == "restarts" else rng.randint(6, 35)
        away[what].append((when, when + long))
        when += long + rng.randint(8, 30)
    return stops, away


@pytest.mark.parametrize("seed,batch,lose", [(1, 5000, 0.0), (2, 1, 0.0), (3, 7, 0.1), (4, 500, 0.3), (5, 3, 0.15),
                                             (6, 5000, 0.2)])
def test_every_minute_is_running_stopped_or_not_read(env, monkeypatch, tmp_path, seed, batch, lose):
    minutes = 240
    stops, away = day(seed, minutes)
    cid, kpis, conns = run(env, monkeypatch, tmp_path, minutes=minutes, stops=stops, batch=batch, lose=lose,
                           seed=seed, **away)
    unread = away["power"] + away["restarts"] + away["source"]      # the internet does not stop the reading
    wrong = []
    for m, said in enumerate(picture(cid, kpis, conns, minutes)):
        truth = "stopped" if any(a <= m < b for a, b in stops) else "running"
        edge = any(m in (a - 1, a, b, b - 1) for a, b in unread)     # "read until" is written up to a minute early
        inside_ = any(a <= m < b for a, b in unread)
        want = {"not read"} if inside_ else {truth}
        if len(said) != 1 or (said != want and not (edge and said <= {truth, "not read"})):
            wrong.append((m, sorted(said), sorted(want)))
    assert not wrong, f"{stops=} {away=} {wrong[:20]}"
