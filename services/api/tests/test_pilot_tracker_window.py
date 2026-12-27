"""Brief 139 (pilot rehearsal break): the tracker's "now" counts only the pilot's own days.

Before, "now" was the 90 days ending today, so on day 25 it also counted the 30 days before the pilot (the baseline):
the rehearsal plant showed 24 stops and MTTR 1.11 h instead of 10 stops and 0.78 h. Baseline and now must not
overlap, or the pilot report compares the baseline with itself.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from api.routes import pilot
from rules import line_health as lh

START = date(2027, 1, 4)


def _wo(day: date, minutes: int, code: str) -> lh.WorkOrderIn:
    t0 = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc).replace(hour=8)
    return lh.WorkOrderIn(id=f"{day}-{code}", machine_id="m1", machine="Filler", opened_at=t0,
                          closed_at=t0 + timedelta(minutes=minutes), failure_code=code, description=None,
                          downtime_minutes=minutes, type="corrective")


ORDERS = [_wo(START - timedelta(days=20), 120, "F201"), _wo(START - timedelta(days=10), 120, "F201"),
          _wo(START + timedelta(days=3), 30, "F201"), _wo(START + timedelta(days=9), 60, "L05")]


def _install(monkeypatch, start: date):
    p = SimpleNamespace(id=uuid4(), line_id=uuid4(), start_date=start, cost_per_hour=25000.0, cost_source=None)
    monkeypatch.setattr(pilot, "_store", lambda: SimpleNamespace(get_pilot=lambda s, i: p, list_results=lambda s, i: []))
    monkeypatch.setattr(pilot, "line_context", lambda s, line_id: SimpleNamespace(line="Line 2", plant="Lakeside"))
    monkeypatch.setattr(pilot, "orders_in", lambda s, line_id, since, until: [
        o for o in ORDERS if since <= o.opened_at.date() <= until])
    monkeypatch.setattr(pilot, "pilot_impact", lambda *a, **k: None)   # brief 140's numbers have their own tests
    _records(monkeypatch)
    return p


def _records(monkeypatch):
    """The downtime read (brief 357) on the same work orders: this line has no stop log."""
    from store import downtime as read

    monkeypatch.setattr(read, "line_records", lambda s, line_id, start, end, **kw: read.LineStops(
        events=[], log_first=None, log_until=None, orders=[o for o in ORDERS if start <= o.opened_at < end],
        orders_first=ORDERS[0].opened_at, orders_until=ORDERS[-1].opened_at))


def test_now_starts_on_the_pilot_start_date(monkeypatch):
    p = _install(monkeypatch, START)
    _, _, _, now, _, _ = pilot._tracker(object(), p.id, START + timedelta(days=24))
    assert (now.since, now.failures, now.mttr_hours, now.repeat_faults) == (START, 2, 0.75, 0)


def test_a_long_pilot_still_looks_back_at_most_the_window(monkeypatch):
    p = _install(monkeypatch, START - timedelta(days=400))
    today = START + timedelta(days=24)
    _, _, _, now, _, _ = pilot._tracker(object(), p.id, today)
    assert now.since == today - timedelta(days=lh.WINDOW_DAYS) and now.failures == 4


def test_baseline_is_the_30_days_before_the_start(monkeypatch):
    seen = {}

    def orders_in(s, line_id, since, until):
        seen["window"] = (since, until)
        return [o for o in ORDERS if since <= o.opened_at.date() <= until]

    monkeypatch.setattr(pilot, "orders_in", orders_in)
    _records(monkeypatch)
    b = pilot._baseline_from(object(), uuid4(), START, START)
    assert seen["window"] == (START - timedelta(days=30), START - timedelta(days=1))
    assert (b["since"], b["until"], b["failures"], b["mttr_hours"], b["repeat_faults"]) == (
        "2026-12-05", "2027-01-03", 2, 2.0, 1)


def test_pilot_pdf_shows_both_windows_and_mttr_to_two_places():
    import io

    import pytest
    from api.reports.line_health import build_pilot_report, render_pilot_pdf

    pypdf = pytest.importorskip("pypdf")
    now = lh.Kpis(since=START, until=START + timedelta(days=24), failures=10, downtime_hours=7.83, mttr_hours=0.78,
                  repeat_faults=3)
    rep = build_pilot_report(line="Line 2", plant="Lakeside", company="", start_date=START, goals=(),
                             cost_per_hour=21600.0, cost_source="Plant finance",
                             baseline={"downtime_hours": 18.92, "mttr_hours": 1.35, "repeat_faults": 4,
                                       "since": "2026-12-05", "until": "2027-01-03"},
                             now=now, results=(), headline="", report_date=START + timedelta(days=24))
    text = " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(render_pilot_pdf(rep))).pages)
    assert "1.35" in text and "0.78" in text
    assert "2026-12-05 to 2027-01-03" in text and "2027-01-04 to 2027-01-28" in text
