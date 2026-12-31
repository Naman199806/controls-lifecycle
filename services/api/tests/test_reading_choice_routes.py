"""Brief 394: the preview says how an ambiguous column was read, and the past-import comparison. No database."""
from datetime import datetime, timezone

from api import reading_choice
from api.routes import import_recheck
from api.routes.import_recheck import _compare, _new_values

WO = b'Work Order,Report Date,Asset,Downtime\nA,05/06/2026,M1,"1,250"\n'


def test_the_key_of_a_file_format_is_its_reader_and_header_row():
    a = reading_choice.format_key("work_orders", reading_choice.csv_headers(WO))
    assert a == reading_choice.format_key("work_orders", ["work order", "report date", "ASSET", "Downtime"])
    assert a != reading_choice.format_key("storeroom", reading_choice.csv_headers(WO))
    assert reading_choice.csv_headers(b"") == []


def test_comparison_lists_only_what_differs():
    t = datetime(2026, 5, 6, tzinfo=timezone.utc)
    stored = {(2, "downtime_minutes"): 1250, (2, "opened_at"): t, (3, "downtime_minutes"): 5}
    new = {(2, "downtime_minutes"): 1, (2, "opened_at"): t}
    got = _compare(stored, new)
    assert (got.compared, got.differing) == (3, 2)
    assert [(d.row, d.stored, d.new) for d in got.differences] == [(2, "1250", "1"), (3, "5", "")]


def test_todays_reading_is_keyed_like_the_stored_rows(monkeypatch):
    monkeypatch.setattr(import_recheck, "with_kept", lambda principal, key, opts: {})
    got = _new_values(None, "process", b'timestamp,Temp\n2026-01-05 08:00,"12,50"\n')
    assert got == {(2, "Temp"): 12.5}
    got = _new_values(None, "mes", b'machine,start,duration_minutes\nM1,2026-01-05 08:00,"12,50"\n')
    assert got[(2, "ended_at")].minute == 12


def test_a_key_with_no_owner_still_reads_a_file():
    from types import SimpleNamespace

    asked = {"decimal": None}
    assert reading_choice.with_kept(SimpleNamespace(user_id=None, tenant_id=None), "storeroom:x", asked) == asked
