"""The downtime read (brief 357) for tests on a fake store; used by these tests and the e2e ones."""
from __future__ import annotations

import pytest


def line_stops(events=(), orders=()):
    """``store.downtime.LineStops`` of these stops and orders, for a fake source that reads none itself."""
    from types import SimpleNamespace

    from store import downtime as read

    got = [SimpleNamespace(id=getattr(e, "ref", None) or getattr(e, "id", None), line_id="line",
                           machine_id=e.machine_id, machine_name=getattr(e, "machine_name", None),
                           started_at=getattr(e, "started_at", None) or e.start,
                           ended_at=getattr(e, "ended_at", None) or e.end,
                           reason_code=getattr(e, "reason_code", None) or getattr(e, "reason", None),
                           reason_text=getattr(e, "reason_text", None), planned=e.planned) for e in events]
    opened = [o.opened_at for o in orders]
    return read.LineStops(events=got, log_first=min((e.started_at for e in got), default=None),
                          log_until=max((e.ended_at for e in got), default=None), orders=list(orders),
                          orders_first=min(opened, default=None), orders_until=max(opened, default=None))


@pytest.fixture(autouse=True)
def _downtime_reads_the_faked_stop_log(monkeypatch):
    """Brief 357: every downtime number comes through ``store.downtime``. Where a test runs on a fake session (no
    database), that read is built from the stop log the test already fakes in ``store.kpis``; it has no work orders."""
    from store import downtime as read

    real_lines, real_line = read.records, read.line_records

    def fake_line(s, line_id, start, end, *, now=None):
        if hasattr(s, "conn"):
            return real_line(s, line_id, start, end, now=now)
        import store

        try:
            events = list(store.kpis.events_for_line(s, line_id, start, end))
        except AttributeError:      # a test with no stop log at all
            events = []
        try:
            orders = list(store.pilot.line_work_orders(s, line_id, since=start, until=end))
        except Exception:  # noqa: BLE001 - a test that fakes no work orders
            orders = []
        opened = [o.opened_at for o in orders]
        return read.LineStops(events=events, log_first=min((e.started_at for e in events), default=None),
                              log_until=max((e.ended_at for e in events), default=None), orders=orders,
                              orders_first=min(opened, default=None), orders_until=max(opened, default=None))

    def fake_lines(s, line_ids, start, end, *, now=None):
        if hasattr(s, "conn"):
            return real_lines(s, line_ids, start, end, now=now)
        return {line: fake_line(s, line, start, end) for line in line_ids}

    monkeypatch.setattr(read, "line_records", fake_line)
    monkeypatch.setattr(read, "records", fake_lines)
