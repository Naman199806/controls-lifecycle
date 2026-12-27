"""Brief 364 on a fake store: one machine's downtime, the counted stops of /v1, work orders alone, and the line
health report's downtime line. Synthetic data only, no database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N
from uuid import uuid4

from downtime_fake import line_stops

from api import downtime as api_downtime
from api.routes.v1 import queries

AT = datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc)
LINE, FILLER, CAPPER = uuid4(), uuid4(), uuid4()
IDS = sorted(str(uuid4()) for _ in range(3))


def stop(ident: str, machine, start: int, end: int, reason: str = "JAM"):
    return N(ref=ident, machine_id=machine, machine_name="Sample machine", started_at=AT + timedelta(minutes=start),
             ended_at=AT + timedelta(minutes=end), reason_code=reason, planned=False)


def order(start: datetime, minutes: int, machine=FILLER):
    return N(id=uuid4(), machine_id=machine, machine="Filler", opened_at=start,
             closed_at=start + timedelta(minutes=minutes), failure_code="F1", downtime_minutes=minutes,
             type="corrective")


def records():
    return line_stops([stop(IDS[0], FILLER, 0, 30), stop(IDS[1], CAPPER, 10, 50, "E-STOP"), stop(IDS[2], FILLER, 60, 80)])


def test_the_machines_of_a_line_add_up_to_the_line():
    window = (AT - timedelta(days=2), AT + timedelta(hours=4))
    got = [api_downtime.machine_out(records(), m, LINE, *window) for m in (FILLER, CAPPER)]
    assert [(d.minutes, d.stops, d.line_minutes) for d in got] == [(50, 2, 90), (40, 1, 90)]
    filler = got[0]
    assert [(d.day, d.stops, d.minutes) for d in filler.days] == [
        ("2026-12-21", 0, 0), ("2026-12-22", 0, 0), ("2026-12-23", 2, 50)]
    assert [(r.reason, r.stops, r.minutes, r.share) for r in filler.reasons] == [("JAM", 2, 50, 1.0)]


def test_work_orders_alone_only_when_they_cover_both_windows():
    week = (AT - timedelta(days=7), AT + timedelta(hours=4))
    base = (AT - timedelta(days=37), week[0])
    both = line_stops([], [order(AT - timedelta(days=20), 140), order(AT, 90)])
    got = api_downtime.work_orders_alone(both, week, base)
    assert (got.this_week, got.baseline_week) == (90, 140)
    assert api_downtime.work_orders_alone(both, week, base, 7 / 30).baseline_week == 32.7
    assert api_downtime.work_orders_alone(line_stops([], [order(AT, 90)]), week, base) is None
    assert api_downtime.work_orders_alone(records(), week, base) is None


def test_counted_stops_add_up_over_pages_and_say_their_source(monkeypatch):
    from rules import downtime as rule

    start, end = AT + timedelta(minutes=20), AT + timedelta(hours=4)
    monkeypatch.setattr(api_downtime, "of_line", lambda s, line, a, b: rule.choose(records(), a, b))
    seen, cursor = [], None
    while True:
        page, cursor = queries.counted_stops(None, LINE, None, start, end, cursor, 2)
        seen += page
        if cursor is None:
            break
    assert {x["source"] for x in seen} == {"stop_log"}
    assert sum(x["counted_seconds"] for x in seen) == 60 * rule.choose(records(), start, end).minutes == 60 * 60
    one, _ = queries.counted_stops(None, LINE, CAPPER, start, end, None, 50)
    assert [x["counted_seconds"] for x in one] == [30 * 60]
