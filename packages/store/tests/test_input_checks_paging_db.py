"""Brief 161: input checks read every row of an import, in pages, and say "checked X of Y" if a safety cap stops
them. Before: MAX_IMPORT_ROWS = 20,000 silently skipped the rest (12,614 of 32,614 stops on one public machine).
Real Postgres with RLS; skipped without a database. Data is synthetic. Plant KPIs on production rows (0072) too."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from parser.mes import import_mes
from store import input_checks as ics
from store import kpis, lines, plants

UTC = timezone.utc
T0 = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)


def a_line(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Paging plant {tag}")
    return lines.create(s, p.id, f"Brick line {tag}")


def stop_log(line: str, n: int) -> bytes:
    rows = [f"{line},{(T0 + timedelta(hours=i)).strftime('%Y-%m-%d %H:%M')},"
            f"{(T0 + timedelta(hours=i, minutes=5)).strftime('%Y-%m-%d %H:%M')},Unplanned" for i in range(n)]
    return ("Line,Start,End,Type\n" + "\n".join(rows) + "\n").encode()


def test_every_row_is_read_in_pages(a, monkeypatch):
    monkeypatch.setattr(ics, "PAGE_ROWS", 2)
    with a() as s:
        ln = a_line(s)
        imp = kpis.save_import(s, "stops.csv", import_mes(stop_log(ln.name, 7)))
        got = ics.import_stops(s, imp.id)
        assert [r.source_row for r in got] == [2, 3, 4, 5, 6, 7, 8]
        assert (got.rows_checked, got.rows_total, got.truncated) == (7, 7, False)


def test_a_safety_cap_says_checked_x_of_y(a, monkeypatch):
    monkeypatch.setattr(ics, "PAGE_ROWS", 2)
    monkeypatch.setattr(ics, "MAX_IMPORT_ROWS", 5)
    with a() as s:
        ln = a_line(s)
        imp = kpis.save_import(s, "stops.csv", import_mes(stop_log(ln.name, 7)))
        got = ics.import_stops(s, imp.id)
        assert (got.rows_checked, got.rows_total, got.truncated) == (5, 7, True)
        assert got.summary == "checked 5 of 7 rows"


def test_counts_are_paged_and_carry_plant_kpis(a, monkeypatch):
    monkeypatch.setattr(ics, "PAGE_ROWS", 1)
    with a() as s:
        ln = a_line(s)
        data = ("Date,Line,Shift start,Shift minutes,Good,Total,Ideal cycle (s),OEE,Availability,Ideal cycle basis\n"
                f"2026-11-02,{ln.name},07:15,495,900,910,20,0.61,0.9,derived\n"
                f"2026-11-03,{ln.name},07:15,495,800,800,20,,,\n").encode()
        cmap = {"date": "Date", "line_ref": "Line", "start": "Shift start", "shift_minutes": "Shift minutes",
                "good": "Good", "total": "Total", "ideal_cycle_seconds": "Ideal cycle (s)"}
        imp = kpis.save_import(s, "counts.csv", import_mes(data, kind="production", column_map=cmap))
        got = ics.import_counts(s, imp.id)
        assert [c.good for c in got] == [900, 800] and got.rows_total == 2
        runs = kpis.runs_for_line(s, ln.id, T0 - timedelta(days=1), T0 + timedelta(days=3))
        assert (runs[0].plant_oee, runs[0].plant_availability, runs[0].ideal_cycle_basis) == (0.61, 0.9, "derived")
        assert runs[1].plant_oee is None and runs[1].ideal_cycle_basis is None


def test_import_warnings_are_kept(a):
    with a() as s:
        ln = a_line(s)
        data = ("Line,Start,End,Duration (min)\n"
                f"{ln.name},2026-11-02 06:00,2026-11-02 06:30,12\n").encode()
        imp = kpis.save_import(s, "stops.csv", import_mes(data))
        assert kpis.get_import(s, imp.id).warnings[0]["row"] == 2
        [ev] = kpis.events_for_line(s, ln.id, T0 - timedelta(days=1), T0 + timedelta(days=1))
        assert ev.ended_at == datetime(2026, 11, 2, 6, 30, tzinfo=UTC)
