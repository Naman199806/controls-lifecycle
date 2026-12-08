"""HMI alarm history exports -> alarm intervals (brief 91). Synthetic fixtures only."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from parser.hmi import HmiParseError, alarm_intervals, parse_alarm_log

FIX = Path(__file__).parent / "fixtures"
UTC = timezone.utc


def test_factorytalk_log_pairs_in_and_out():
    log = parse_alarm_log((FIX / "hmi_ftview_alarm_log.csv").read_bytes())
    assert log.format == "factorytalk_view"
    assert [e.state for e in log.entries][:3] == ["active", "ack", "cleared"]
    assert log.bad_rows and "time" in log.bad_rows[0]["reason"]
    assert log.naive_times is True                      # no offset in the file: read as UTC unless tz given
    iv = alarm_intervals(log)
    assert [(i.number, i.start, i.end) for i in iv] == [
        ("101", datetime(2026, 12, 1, 6, 0, 5, tzinfo=UTC), datetime(2026, 12, 1, 6, 4, 5, tzinfo=UTC)),
        ("104", datetime(2026, 12, 1, 7, 10, tzinfo=UTC), datetime(2026, 12, 1, 7, 12, 30, tzinfo=UTC)),
        ("301", datetime(2026, 12, 1, 8, 0, tzinfo=UTC), None),          # never cleared in the file
    ]
    assert iv[0].text == "Infeed jam" and iv[0].duration_s == 240


def test_wincc_log_with_timezone():
    log = parse_alarm_log((FIX / "hmi_wincc_alarm_log.csv").read_bytes(), tz="Europe/Berlin")
    assert log.format == "wincc" and log.naive_times is False
    iv = alarm_intervals(log)
    assert iv[0].number == "1" and iv[0].start == datetime(2026, 12, 2, 9, 0, tzinfo=UTC)   # CET = UTC+1
    assert iv[1].number == "17" and iv[1].duration_s == 180


def test_interval_columns_without_state():
    data = b"Alarm Time,Return Time,Alarm Number,Message\n2026-12-03 06:00:00,2026-12-03 06:05:00,7,Jam\n"
    iv = alarm_intervals(parse_alarm_log(data))
    assert len(iv) == 1 and iv[0].duration_s == 300 and iv[0].number == "7"


def test_repeated_in_without_out_is_one_interval():
    data = b"Time,Number,Text,State\n2026-12-03 06:00:00,7,Jam,In\n2026-12-03 06:01:00,7,Jam,In\n" \
           b"2026-12-03 06:02:00,7,Jam,Out\n"
    iv = alarm_intervals(parse_alarm_log(data))
    assert len(iv) == 1 and iv[0].start.minute == 0 and iv[0].end.minute == 2


def test_not_an_alarm_log():
    with pytest.raises(HmiParseError):
        parse_alarm_log(b"a,b,c\n1,2,3\n")
    with pytest.raises(HmiParseError):
        parse_alarm_log(b"Time,Number,Text,State\n", tz="Not/AZone")
