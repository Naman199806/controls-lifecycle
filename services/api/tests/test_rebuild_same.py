"""Brief 372: an upload works out only the events and counts, one machine at a time. They must be, item for item, what
`rules.signals.report` gives for the same values: the rules for stops and counts do not change. Synthetic values."""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import pytest

from api.routes import connections as routes
from rules import shift as rs
from rules import signals as sg

START = datetime(2026, 12, 1, 5, 40, tzinfo=timezone.utc)


def messy(seed: int):
    """A few hours of several machines: repeated and unknown states, late reason codes, counter resets, values that are
    no number, the same moment twice, machines that start late, with no counter or with no values at all."""
    rng = random.Random(seed)
    end = START + timedelta(hours=rng.choice((1, 3, 7)))
    machines = [sg.MachineConfig(machine_id=f"m{n}", line_id="line", reasons={"F1": "Jam"},
                                 planned_codes=frozenset({"CIP"}),
                                 ideal_cycle_seconds=rng.choice((None, 0.8))) for n in range(rng.randint(1, 6))]
    values = []
    for m in machines:
        first = START + timedelta(seconds=rng.choice((-30, 0, 900)))
        roles = rng.choice((("run_state", "good_count", "reject_count", "fault_code"), ("run_state", "fault_code"),
                            ("good_count",), ()))
        for role in roles:
            ts, count = first, 0
            while ts < end + timedelta(seconds=60):
                if role == "run_state":
                    v = rng.choice((1, 1, 1.0, 2, 3, "fault", "what", None, True))
                elif role == "fault_code":
                    v = rng.choice(("", "F1", "CIP", 0, "F9", None))
                else:
                    count = 0 if rng.random() < 0.01 else count + rng.randint(0, 30)
                    v = count if rng.random() > 0.02 else rng.choice(("bad", None))
                values.append(sg.Signal(m.machine_id, role, ts, v, f"{m.machine_id}.{role}@{ts.isoformat()}"))
                ts += timedelta(seconds=rng.choice((0, 1, 4, 10, 61, 600)) if role != "good_count" else rng.randint(1, 90))
    rng.shuffle(values)
    gaps = [(a, a + timedelta(seconds=rng.randint(1, 1500)))
            for a in (START + timedelta(seconds=rng.randint(0, 9000)) for _ in range(rng.choice((0, 0, 3))))]
    calendar = rs.Calendar(tz="Europe/Berlin", shifts=(rs.ShiftDef(name="Early", start=datetime.min.time().replace(hour=6),
                                                                    end=datetime.min.time().replace(hour=8)),))
    shifts = rng.choice((None, rs.shift_windows(calendar, START, end)))
    return values, machines, START, end, shifts, gaps


@pytest.mark.parametrize("seed", range(150))
def test_the_same_events_and_counts_as_the_whole_report(seed):
    values, machines, start, end, shifts, gaps = messy(seed)
    want = sg.report(values, machines, start=start, end=end, shifts=shifts, gaps=gaps)
    events, counts, _unread = routes._events_and_counts(values, machines, start=start, end=end, shifts=shifts, gaps=gaps)
    assert events == want.events
    assert counts == want.counts
