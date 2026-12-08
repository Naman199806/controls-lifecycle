from pathlib import Path

import pytest

from parser.robots import RobotParseError, looks_like_robot_alarm_csv, parse_robot_alarm_csv

FIX = Path(__file__).resolve().parents[1] / "fixtures"


def test_fanuc_alarm_log():
    r = parse_robot_alarm_csv((FIX / "robot_alarms_fanuc.csv").read_bytes())
    assert r.document_kind == "robot_alarm_csv" and r.devices == []
    assert len(r.events) == 4
    newest = r.events[0]  # newest first
    assert newest.code == "SRVO-062" and newest.occurred_at == "2026-12-02T06:30:00Z"
    assert newest.severity == "fault" and newest.raw_severity == "SERVO"
    sev = {e.code: e.severity for e in r.events}
    assert sev["INTP-105"] == "warning" and sev["MOTN-017"] == "fault"
    assert r.bad_rows == [{"row": 5, "reason": "unreadable time 'not a date'"}]
    assert any("UTC" in w for w in r.warnings)


def test_abb_event_log_split_date_time_semicolon():
    r = parse_robot_alarm_csv((FIX / "robot_alarms_abb.csv").read_bytes())
    assert [e.code for e in r.events] == ["10010", "10012", "50204"]
    assert r.events[-1].occurred_at == "2026-12-02T10:15:00Z"
    assert [e.severity for e in r.events] == ["info", "warning", "fault"]
    assert r.events[-1].text == "Motion supervision"


def test_metadata_summary():
    meta = parse_robot_alarm_csv((FIX / "robot_alarms_fanuc.csv").read_bytes()).metadata()
    assert meta["alarm_count"] == 4
    assert meta["by_severity"] == {"fault": 3, "warning": 1}
    assert meta["top_codes"][0] == {"code": "SRVO-062", "text": "BZAL alarm (Group:1 Axis:2)", "count": 2}
    assert meta["first_at"] == "2026-11-30T08:12:03Z" and meta["last_at"] == "2026-12-02T06:30:00Z"
    assert len(meta["alarms"]) == 4


def test_detection():
    assert looks_like_robot_alarm_csv((FIX / "robot_alarms_fanuc.csv").read_bytes())
    assert looks_like_robot_alarm_csv((FIX / "robot_alarms_abb.csv").read_bytes())
    assert not looks_like_robot_alarm_csv((FIX / "gx_iqr_utf8.csv").read_bytes())
    assert not looks_like_robot_alarm_csv(b"\x00\x01")


def test_unknown_severity_and_no_severity_column():
    r = parse_robot_alarm_csv(b"Time,Code,Text\n2026-01-01T00:00:00Z,X1,thing\n")
    assert r.events[0].severity == "unknown" and r.events[0].raw_severity is None


def test_aware_time_kept_utc():
    r = parse_robot_alarm_csv(b"Time,Code,Text\n2026-01-01T01:00:00+01:00,X1,thing\n")
    assert r.events[0].occurred_at == "2026-01-01T00:00:00Z"
    assert not any("UTC" in w for w in r.warnings)


@pytest.mark.parametrize("data", [b"", b"a,b,c\n1,2,3\n", b"Time,Code,Text\n"])
def test_rejects(data):
    with pytest.raises(RobotParseError):
        parse_robot_alarm_csv(data)


def test_row_limit(monkeypatch):
    import parser.robots.alarms as alarms

    monkeypatch.setattr(alarms, "MAX_ALARM_ROWS", 2)
    rows = "".join(f"2026-01-0{i}T00:00:00Z,C{i},t\n" for i in range(1, 5))
    with pytest.raises(RobotParseError) as e:
        parse_robot_alarm_csv(("Time,Code,Text\n" + rows).encode())
    assert e.value.details["limit"] == 2
