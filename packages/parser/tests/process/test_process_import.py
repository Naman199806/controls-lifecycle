"""Process-parameter CSV import (historian / MES / PLC-log exports). Synthetic fixtures only."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from parser.process import (
    MAX_ROWS, ProcessLimitError, ProcessParseError, downsample, import_process_csv, import_spec_csv,
    split_unit,
)

FIX = Path(__file__).parent / "fixtures"


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


# ---- wide layout -----------------------------------------------------------------------------

def test_wide_layout_reads_every_parameter_with_its_unit():
    r = import_process_csv(FIX / "process_wide.csv")
    assert r.layout == "wide" and r.timestamp_column == "Timestamp"
    assert sorted(r.parameters) == ["Barrel temp", "Cycle time", "Hold pressure"]
    temp = r.parameters["Barrel temp"]
    assert temp.unit == "degC"
    assert [s.value for s in temp.samples] == [210.1, 209.8, 210.3, 210.2]
    assert temp.samples[0].ts == utc(2026, 11, 2, 8, 0) and temp.samples[0].source_row == 2
    assert r.parameters["Hold pressure"].unit == "bar"
    # blank cell is not data and not an error
    assert [s.source_row for s in r.parameters["Hold pressure"].samples] == [2, 3, 5, 7]


def test_wide_layout_rejects_bad_cells_and_bad_timestamps_with_row_numbers():
    r = import_process_csv(FIX / "process_wide.csv")
    reasons = {(x.row_number, x.column): x.reason for x in r.rejected}
    assert reasons[(5, "Barrel temp [degC]")].startswith("Barrel temp is not a number")
    assert (6, "Timestamp") in reasons and "not a date" in reasons[(6, "Timestamp")]
    assert r.total_rows == 6
    assert r.sample_count == 4 + 4 + 5


def test_samples_are_sorted_by_time_even_when_the_file_is_not():
    text = "time,Torque [Nm]\n2026-11-02 08:02,3\n2026-11-02 08:00,1\n2026-11-02 08:01,2\n"
    r = import_process_csv(text)
    assert [s.value for s in r.parameters["Torque"].samples] == [1.0, 2.0, 3.0]
    assert [s.source_row for s in r.parameters["Torque"].samples] == [3, 4, 2]


def test_wide_needs_a_timestamp_column_or_a_mapping():
    with pytest.raises(ProcessParseError) as e:
        import_process_csv("when,Torque\n2026-11-02,1\n")
    assert e.value.code == "PARSER_PROCESS_INVALID" and "headers" in e.value.details
    r = import_process_csv("when,Torque\n2026-11-02,1\n", timestamp_column="when")
    assert r.parameters["Torque"].samples[0].value == 1.0


def test_epoch_milliseconds_and_percent_units():
    r = import_process_csv(FIX / "process_epoch.csv")
    s = r.parameters["Spindle load"]
    assert s.unit == "%"
    assert s.samples[0].ts == datetime.fromtimestamp(1793606400, tz=timezone.utc)
    assert s.samples[1].ts == datetime.fromtimestamp(1793606460, tz=timezone.utc)


def test_negative_values_and_exponents_are_numbers():
    r = import_process_csv("ts,Vacuum [mbar],Offset\n2026-11-02T08:00:00,1.5e-3,-0.25\n")
    assert r.parameters["Vacuum"].samples[0].value == pytest.approx(0.0015)
    assert r.parameters["Offset"].samples[0].value == -0.25 and r.parameters["Offset"].unit is None


# ---- long layout -----------------------------------------------------------------------------

def test_long_layout_semicolon_decimal_comma_day_first():
    r = import_process_csv(FIX / "process_long.csv")
    assert r.layout == "long"
    assert sorted(r.parameters) == ["Line4/Press1/OilTemp", "Line4/Press1/Torque"]
    tq = r.parameters["Line4/Press1/Torque"]
    assert tq.unit == "Nm" and [s.value for s in tq.samples] == [12.5, 12.7]
    assert tq.samples[0].ts == utc(2026, 11, 2, 8, 0)
    assert [(x.row_number, x.column) for x in r.rejected] == [(6, "Value")]


def test_long_layout_explicit_columns():
    text = "name,reading,when\nP1,3.0,2026-11-02T08:00:00Z\n"
    r = import_process_csv(text, layout="long", tag_column="name", value_column="reading",
                           timestamp_column="when")
    assert r.parameters["P1"].samples[0].value == 3.0


def test_long_layout_unit_in_tag_name_is_split():
    r = import_process_csv("tag,value,time\nTemp [degC],1,2026-11-02T08:00:00Z\n")
    assert list(r.parameters) == ["Temp"] and r.parameters["Temp"].unit == "degC"


def test_conflicting_units_for_one_parameter_reject_the_row():
    text = "tag,value,time,unit\nT,1,2026-11-02T08:00:00Z,degC\nT,2,2026-11-02T08:01:00Z,degF\n"
    r = import_process_csv(text)
    assert [s.value for s in r.parameters["T"].samples] == [1.0]
    assert r.rejected[0].row_number == 3 and "unit" in r.rejected[0].reason


# ---- caps and errors -------------------------------------------------------------------------

def test_row_cap_raises_a_limit_error():
    text = "ts,P\n" + "".join(f"2026-11-02T08:{i % 60:02d}:00Z,{i}\n" for i in range(11))
    with pytest.raises(ProcessLimitError) as e:
        import_process_csv(text, max_rows=10)
    assert e.value.code == "PARSER_PROCESS_INVALID" and e.value.details["max_rows"] == 10
    assert MAX_ROWS >= 100_000


def test_samples_per_parameter_cap_raises():
    text = "ts,P,Q\n" + "".join(f"2026-11-02T08:{i:02d}:00Z,{i},{i}\n" for i in range(6))
    with pytest.raises(ProcessLimitError) as e:
        import_process_csv(text, max_samples_per_parameter=5)
    assert e.value.details["max_samples_per_parameter"] == 5


def test_too_many_parameters_raises():
    headers = ",".join(f"P{i}" for i in range(4))
    with pytest.raises(ProcessLimitError):
        import_process_csv(f"ts,{headers}\n2026-11-02,1,2,3,4\n", max_parameters=3)


@pytest.mark.parametrize("text", ["", "   \n", "ts\n2026-11-02\n"])
def test_empty_or_parameterless_files_are_invalid(text):
    with pytest.raises(ProcessParseError):
        import_process_csv(text)


def test_bad_layout_name():
    with pytest.raises(ProcessParseError):
        import_process_csv("ts,P\n2026-11-02,1\n", layout="matrix")


def test_bytes_cp1252_and_bom():
    data = "﻿ts,Temp [°C]\n2026-11-02T08:00:00Z,1\n".encode("utf-8")
    assert import_process_csv(data).parameters["Temp"].unit == "°C"
    data = "ts,Temp [°C]\n2026-11-02T08:00:00Z,1\n".encode("cp1252")
    assert import_process_csv(data).parameters["Temp"].unit == "°C"


@pytest.mark.parametrize("header,expected", [
    ("Barrel temp [degC]", ("Barrel temp", "degC")),
    ("Hold pressure (bar)", ("Hold pressure", "bar")),
    ("Torque", ("Torque", None)),
    ("Speed (rpm) [x]", ("Speed (rpm)", "x")),
    ("  Flow  [ l/min ] ", ("Flow", "l/min")),
])
def test_split_unit(header, expected):
    assert split_unit(header) == expected


# ---- spec limits -----------------------------------------------------------------------------

def test_spec_csv():
    r = import_spec_csv(FIX / "specs.csv")
    by = {s.parameter: s for s in r.specs}
    assert by["Barrel temp"].lsl == 205 and by["Barrel temp"].usl == 215 and by["Barrel temp"].target == 210
    assert by["Barrel temp"].unit == "degC" and by["Barrel temp"].source_row == 2
    assert by["Cycle time"].lsl is None and by["Cycle time"].usl == 34
    assert [(x.row_number, "LSL" in x.reason) for x in r.rejected] == [(5, True)]


def test_spec_csv_alias_headers_and_validation():
    r = import_spec_csv("tag,min,max,nominal\nP,1,3,5\nQ,,,\nR,1,2,1.5\n")
    assert [s.parameter for s in r.specs] == ["R"]
    reasons = [x.reason for x in r.rejected]
    assert "target" in reasons[0] and "at least one" in reasons[1]


def test_spec_csv_needs_a_parameter_column():
    with pytest.raises(ProcessParseError):
        import_spec_csv("lsl,usl\n1,2\n")


# ---- downsampling ----------------------------------------------------------------------------

def test_downsample_keeps_extremes_and_required_points():
    values = [0.0] * 1000
    values[123] = 50.0
    values[777] = -40.0
    idx = downsample(values, 100, keep={500})
    assert len(idx) <= 100 + 1
    assert {123, 777, 500, 0, 999} <= set(idx)
    assert idx == sorted(idx)


def test_downsample_small_series_is_identity():
    assert downsample([1.0, 2.0, 3.0], 10) == [0, 1, 2]
    assert downsample([], 10) == []
