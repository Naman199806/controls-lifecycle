"""What is stored of the changeovers and what a page reads (brief 380), with a store in memory. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from rules import changeover_store as found

NOW = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)
LINE, CONN = uuid.UUID(int=1), uuid.UUID(int=2)
SETTING = {"connection_id": str(CONN), "product_address": "Recipe", "count_address": "Count", "ideal_rate_per_min": 100.0,
           "target_pct": 90.0, "sustain_minutes": 5.0, "ideal_by_product": {}}


def at(hours: float) -> datetime:
    return NOW + timedelta(hours=hours)


class FakeStore:
    """One line with a counter once a minute (100 a minute) that stands 30 minutes at each product change."""

    def __init__(self, changes=((-50, "B"), (-26, "A"), (-3, "B")), floor=None):
        self.products = [(at(-72), "A")] + [(at(h), p) for h, p in changes]
        good, self.counts = 0, []
        for m in range(-72 * 60, 1):
            good += 0 if any(h * 60 < m <= h * 60 + 30 for h, _p in changes) else 100
            self.counts.append((at(m / 60), float(good)))
        self.floor, self.stops, self.state, self.rows = floor, [], {}, []

    def get_setting(self, s, line_id):
        return dict(SETTING)

    def line_ref(self, s, line_id):
        return {"id": str(LINE), "plant_id": "p"}

    def clock(self, s, cid):
        return None, self.floor

    def signals(self, s, cid, address, start, end, *, every=False):
        return [(t, v) for t, v in (self.products if address == "Recipe" else self.counts) if start <= t < end]

    def value_before(self, s, cid, address, when):
        got = [x for x in (self.products if address == "Recipe" else self.counts) if x[0] < when]
        return got[-1] if got else None

    def changeover_stops(self, s, line_id, plant_id, start, end):
        return [x for x in self.stops if x["start"] < end and (x["end"] is None or x["end"] >= start)]

    def oldest_value(self, s, cid, addresses):
        return self.counts[0][0]

    def lock_state(self, s, tenant_id, line_id):
        return self.found_state(s, line_id)

    def found_state(self, s, line_id):
        return self.state.get("upto"), self.state.get("stops", [])

    def replace_found(self, s, tenant_id, line_id, cid, since, upto, items, stops):
        self.rows = [r for r in self.rows if not (since <= r["settled_at"] < upto)] + [dict(x, held=True) for x in items]
        self.rows.sort(key=lambda r: r["started_at"])
        self.state = {"upto": upto, "stops": [list(x) for x in stops]}

    def keep_upto(self, s, line_id, upto):
        self.state["upto"] = upto

    def stored(self, s, line_id, start, upto):
        return [r for r in self.rows if r["started_at"] >= start and ((upto and r["settled_at"] < upto) or not r["held"])]


def run_job(db, now=NOW):
    steps = 1
    while found.step(db, None, uuid.uuid4(), LINE, now):
        steps += 1
    return steps


def shown(db, now=NOW):
    return [(x["started_at"], x["ended_at"], x["to_product"], x["raw_removed"])
            for x in found.page(db, None, db.line_ref(None, LINE), LINE, SETTING, now - timedelta(days=30), now)]


def test_the_job_stores_a_day_at_a_time_and_the_page_does_not_change():
    db = FakeStore()
    live = shown(db)
    assert [(a, b) for a, b, *_ in live] == [(at(h), at(h + 0.5)) for h in (-50, -26, -3)]
    assert run_job(db) == 3 and [r["started_at"] for r in db.rows] == [at(-50), at(-26), at(-3)]
    assert shown(db) == live
    kept = db.rows[0]
    assert kept["rule"].endswith("held for 5 minutes.") and {v["signal"] for v in kept["came_from"]} == {"product", "count"}
    assert [v["value"] for v in kept["came_from"] if v["signal"] == "product"] == ["A", "B"]


def test_a_changeover_is_stored_only_once_the_hour_it_ended_in_is_finished():
    db = FakeStore(changes=((-0.75, "B"),))
    early = at(-0.1)                                                  # 13:54, it ended at 13:45
    run_job(db, early)
    assert db.rows == [] and [(a, b) for a, b, *_ in shown(db, early)] == [(at(-0.75), at(-0.25))]
    run_job(db)
    assert [r["started_at"] for r in db.rows] == [at(-0.75)]


def test_after_the_values_go_the_stored_rows_stay_and_say_so():
    db = FakeStore()
    found.settle(db, None, uuid.uuid4(), LINE, at(-24), NOW)          # nothing ran before the values go
    live = shown(db)
    db.floor = at(-24)
    for r in db.rows:
        r["held"] = r["started_at"] >= db.floor
    db.counts = [x for x in db.counts if x[0] >= at(-24.1)]
    db.products = [x for x in db.products if x[0] >= at(-26)]
    assert [x[:3] for x in shown(db)] == [x[:3] for x in live]
    assert [x[3] for x in shown(db)] == [True, True, False]
    db.state["upto"] = None                                           # new settings: only what is held is read again
    run_job(db)
    assert [x[:3] for x in shown(db)] == [x[:3] for x in live]


def test_a_reason_given_to_an_earlier_stop_moves_the_watermark_back_and_never_forward():
    db = FakeStore()
    run_job(db)
    db.stops = [{"id": "s1", "start": at(-10), "end": at(-9.5)}]
    assert len(shown(db)) == 4                                        # shown before the job has run again
    run_job(db)
    assert len(db.rows) == 4 and len(shown(db)) == 4
    upto, stops = db.found_state(None, LINE)
    assert stops and found.complete_upto(db, None, {"plant_id": "p"}, LINE, at(-20), stops, None) == at(-20)


def test_a_corrected_clock_moves_the_times_read_and_a_line_without_values_stores_nothing():
    from types import SimpleNamespace

    db = FakeStore(changes=((-26, "A"),))
    db.products[0] = (at(-72), "B")
    db.clock = lambda s, cid: (SimpleNamespace(seconds=420.0, from_ts=at(-40), until_ts=None), None)
    assert [x[0] for x in shown(db)] == [at(-26) + timedelta(minutes=7)]
    found.settle(db, None, uuid.uuid4(), LINE, at(-24), NOW)
    assert [r["started_at"] for r in db.rows] == [at(-26) + timedelta(minutes=7)]

    db = FakeStore()
    db.oldest_value = lambda s, cid, addresses: None
    assert run_job(db) == 1 and db.rows == []
    found.settle(db, None, uuid.uuid4(), LINE, at(-24), NOW)
    db.get_setting = lambda s, line_id: {**SETTING, "connection_id": None}
    assert run_job(db) == 1
    found.settle(db, None, uuid.uuid4(), LINE, at(-24), NOW)
    assert db.rows == [] and db.state == {}


def test_a_tag_that_is_not_set_reads_nothing_and_the_job_carries_on_from_where_it_got_to():
    db = FakeStore()
    db.get_setting = lambda s, line_id: {**SETTING, "product_address": None}
    run_job(db)
    assert db.rows == [] and db.state["upto"] == NOW
    db.floor = at(-24)                          # everything before it is gone: the job never goes back behind it
    db.state["upto"] = at(-48)
    assert run_job(db) == 1 and db.state["upto"] == NOW
