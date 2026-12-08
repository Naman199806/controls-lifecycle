"""HMI alarm configuration exports -> alarm map rows (brief 91). Synthetic fixtures only."""
from __future__ import annotations

import io
from pathlib import Path

import pytest

from parser.hmi import (
    AlarmDef, HmiParseError, MAX_ALARMS, detect_config_format, parse_alarm_config, parse_factorytalk_alarm_xml,
    parse_tabular_alarm_list,
)

FIX = Path(__file__).parent / "fixtures"


def by_number(result):
    return {a.number: a for a in result.alarms}


def test_factorytalk_view_bit_and_value_triggers():
    res = parse_factorytalk_alarm_xml((FIX / "hmi_ftview_alarms.xml").read_bytes())
    assert res.format == "factorytalk_view"
    a = by_number(res)
    # bit trigger: trigger-value N is bit N-1 of the trigger word (FactoryTalk View ME "Bit" trigger)
    assert a["101"] == AlarmDef(number="101", text="Infeed jam", tag="[PLC1]Filler_Alarms", bit=0,
                                trigger="bit", trigger_value=None, severity=1, source_row=a["101"].source_row)
    assert a["104"].bit == 3 and a["104"].severity == 2
    # value trigger without an identifier: the trigger value is the alarm number, text from a child element
    assert a["12"].trigger == "value" and a["12"].trigger_value == "12" and a["12"].bit is None
    assert a["12"].text == "Servo drive fault" and a["12"].tag == "[PLC1]Filler_FaultCode"
    assert a["301"].tag == "[PLC1]Capper_Alarms"          # "::" shortcut prefix stripped
    assert a["101"].fault_code == "101"
    # the message whose trigger is not defined is reported, not guessed
    assert len(res.alarms) == 4
    assert any("T9" in w["reason"] for w in res.bad_rows)


def test_factorytalk_alarms_and_events_digital_and_analog():
    res = parse_factorytalk_alarm_xml((FIX / "hmi_ftae_alarms.xml").read_bytes())
    assert res.format == "factorytalk_ae"
    a = by_number(res)
    assert a["GuardDoorOpen"].trigger == "digital" and a["GuardDoorOpen"].trigger_value == "InputFalse"
    assert a["GuardDoorOpen"].tag == "[PLC1]Guard_Door_Closed" and a["GuardDoorOpen"].bit is None
    assert a["EStop"].tag == "[PLC1]Safety_Word" and a["EStop"].bit == 3      # bit address split off
    assert a["TankLevelHigh"].trigger == "analog" and a["TankLevelHigh"].text == "Tank level high"


def test_wincc_alarm_list_csv():
    res = parse_tabular_alarm_list((FIX / "hmi_wincc_alarms.csv").read_bytes())
    assert res.format == "wincc"
    a = by_number(res)
    assert set(a) == {"1", "2", "17"}
    assert a["2"].text == "Low air pressure" and a["2"].tag == "DB_Alarms.AlarmWord1" and a["2"].bit == 3
    assert a["17"].trigger == "bit"
    reasons = sorted(r["reason"] for r in res.bad_rows)
    assert len(reasons) == 2 and any("number" in r for r in reasons) and any("bit" in r for r in reasons)


def test_wincc_alarm_list_xlsx():
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ID", "Name", "Alarm text [en-US]", "Trigger tag", "Trigger bit"])
    ws.append([5, "Alarm_Five", "Bottle fallen", "AlarmWord3", 2])
    buf = io.BytesIO()
    wb.save(buf)
    res = parse_alarm_config(buf.getvalue(), filename="HMIAlarms.xlsx")
    assert res.format == "wincc"
    assert res.alarms[0].number == "5" and res.alarms[0].bit == 2 and res.alarms[0].tag == "AlarmWord3"


def test_weintek_alarm_csv():
    res = parse_tabular_alarm_list((FIX / "hmi_weintek_alarms.csv").read_bytes())
    assert res.format == "weintek"
    a = by_number(res)
    assert a["1"].text == "Conveyor overload" and a["1"].tag == "LB-100" and a["1"].bit is None
    assert a["2"].tag == "D-200" and a["2"].bit == 5
    assert a["3"].trigger == "value" and a["3"].trigger_value == "7"


def test_detect_and_dispatch():
    assert detect_config_format((FIX / "hmi_ftview_alarms.xml").read_bytes()) == "factorytalk_view"
    assert detect_config_format((FIX / "hmi_ftae_alarms.xml").read_bytes()) == "factorytalk_ae"
    assert detect_config_format((FIX / "hmi_wincc_alarms.csv").read_bytes()) == "wincc"
    assert parse_alarm_config((FIX / "hmi_weintek_alarms.csv").read_bytes(), filename="a.csv").format == "weintek"


def test_rejects_entities_and_garbage():
    evil = b"""<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "boom">]><alarms><messages>&x;</messages></alarms>"""
    with pytest.raises(HmiParseError) as e:
        parse_alarm_config(evil, filename="evil.xml")
    assert e.value.code == "PARSER_HMI_INVALID"
    with pytest.raises(HmiParseError):
        parse_alarm_config(b"<not-closed", filename="x.xml")
    with pytest.raises(HmiParseError):
        parse_alarm_config(b"just,some,columns\n1,2,3\n", filename="x.csv")
    with pytest.raises(HmiParseError):
        parse_alarm_config(b"", filename="x.csv")


def test_row_limit():
    rows = ["ID,Alarm text,Trigger tag,Trigger bit"] + [f"{i},A{i},W{i // 16},{i % 16}" for i in range(MAX_ALARMS + 1)]
    with pytest.raises(HmiParseError) as e:
        parse_tabular_alarm_list("\n".join(rows).encode())
    assert e.value.details["max_rows"] == MAX_ALARMS


def test_duplicate_numbers_keep_first_and_report():
    data = b"ID,Alarm text,Trigger tag,Trigger bit\n1,A,W1,0\n1,B,W1,1\n"
    res = parse_tabular_alarm_list(data)
    assert [a.text for a in res.alarms] == ["A"]
    assert res.bad_rows[0]["reason"].startswith("duplicate")
