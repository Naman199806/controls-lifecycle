"""Brief 376: the report of a machine run is built from the reads by the API and by the daily job alike. Synthetic."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

from rules import data_quality, signals
from rules import machine_test as mt
from rules import source_clock as sc

T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
MID, CID, LID = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def conn(label="Line 1 PLC", address="ns=4;s=Line.State", kind="opcua"):
    return N(id=CID, line_id=LID, line_name="Line 1", kind=kind, endpoint_label=label,
             browse=[{"address": address, "name": "Line/State"}], health={"collector": "up"})


ROWS = [N(address="S", machine_id=MID, role="run_state", params={"running": ["1"], "stopped": ["0"]}),
        N(address="G", machine_id=MID, role="good_count", params={"ideal_cycle_seconds": 2}),
        N(address="F", machine_id=MID, role="fault_code", params={"reasons": {"7": "Jam"}, "planned_codes": [9]})]


class Store:
    """Stored values as the source sent them; `shift` minutes slow."""

    def __init__(self, shift=0):
        values = [("S", 0, 1), ("S", 10, 0), ("S", 12, 1), ("G", 0, 0), ("G", 30, 300), ("G", 31, "n/a")]
        self.raw = [N(address=a, ts=at(m - shift), value=v) for a, m, v in values]

    def get_map(self, s, cid):
        return ROWS

    def signals_between(self, s, cid, start, end, *, addresses=None):
        return [r for r in self.raw if start <= r.ts < end and r.address in addresses]

    def last_before(self, s, cid, when, addresses):
        best = {}
        for r in sorted(self.raw, key=lambda r: r.ts):
            if r.ts < when and r.address in addresses:
                best[r.address] = r
        return list(best.values())

    def gaps_between(self, s, cid, start, end):
        return []

    def last_signal_at(self, s, cid):
        return max(r.ts for r in self.raw)

    def source_lag(self, s, cid, since, enough=None):
        return 420.0


TESTS = N(arrivals=lambda s, c, a, x, y: [(at(0), at(0))], reading_stretches=lambda s, c, a, b: [(a, b)])


def run():
    got = N(id=uuid.uuid4(), connection_id=CID, machine_id=MID, person_name="Priya Shah", started_at=T0,
            ends_at=at(40), stopped_at=None, limits={})
    got.over_at = lambda: got.ends_at
    return got


def test_the_report_holds_the_run_and_what_was_seen():
    r = run()
    obs = mt.observe(Store(), TESTS, None, conn(), MID, T0, at(40))
    assert obs.stops == [(at(10), at(12))] and obs.counts == [(at(0), 0.0), (at(30), 300.0)]
    taps = [N(kind="stopped", at=at(10), value=None), N(kind="running", at=at(12), value=None)]
    body = mt.report_body(r, conn(), machine_name="Filler", source="real", obs=obs, corrected=False, taps=taps,
                          now=at(50))
    assert body["run"]["machine_name"] == "Filler" and not body["run"]["running"] and body["as_of"] == at(40)
    assert mt.judged_end(r, at(-5)) == T0 + timedelta(seconds=1) and body["kept_at"] is None


def test_a_corrected_clock_moves_what_is_read():
    fix = sc.of(N(seconds=420, from_ts=at(-60), until_ts=None))
    obs = mt.observe(Store(shift=7), TESTS, None, conn(), MID, T0, at(40), fix)
    assert obs.stops == [(at(10), at(12))] and obs.arrivals == [(at(7), at(0))]
    seen = sc.Corrected(Store(shift=7), fix)
    assert seen.last_signal_at(None, CID) == at(31) and seen.source_lag(None, CID, T0, 60) == 0.0
    assert seen.gaps_between(None, CID, T0, at(40)) == [] and seen.get_map(None, CID) == ROWS
    ended = sc.Corrected(Store(), sc.Correction(seconds=60, from_ts=at(-60), until_ts=at(-30)))
    assert [r.address for r in ended.last_before(None, CID, at(5), ["S", "G"])] == ["G", "S"]
    assert sc.of(None) is None


def test_the_map_and_the_values_become_signals():
    machines, addr = signals.machine_configs(ROWS, LID)
    assert machines[0].ideal_cycle_seconds == 2 and machines[0].planned_codes == frozenset({"9"})
    got = signals.signals_from(Store().raw + [N(address="unmapped", ts=T0, value=1)], addr)
    assert len(got) == 6 and got[0].ref == f"S@{T0.isoformat()}"


def test_simulator_real_or_unknown():
    assert mt.what_it_is(conn(), sample=False) == "real"
    assert mt.what_it_is(conn(label="Line 1 (simulated)"), sample=False) == "simulator"
    assert mt.what_it_is(conn(kind="sql"), sample=False) == "unknown"
    assert mt.source_of_run("real", "real") == "real" and mt.source_of_run("real", "simulator") == "simulator"
    assert mt.source_of_run("real", "unknown") == "unknown"


def test_time_before_the_removal_line_is_not_a_gap():
    inputs = N(signals=[], samples=[], stops=[], drift_seconds=None, kept_from=at(30))
    out = data_quality.assess_inputs(inputs, start=T0, end=at(60), now=at(60))
    assert out is not None
