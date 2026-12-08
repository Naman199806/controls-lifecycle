"""Alarm word decoding: bit changes on a configured word/DINT + the alarm map -> raised / cleared alarms."""
from __future__ import annotations

from parser.hmi import AlarmDef, AlarmWordDecoder


def bit(n, b, tag="W"):
    return AlarmDef(number=n, text=f"alarm {n}", tag=tag, bit=b, trigger="bit")


def test_bits_raise_and_clear():
    d = AlarmWordDecoder([bit("1", 0), bit("2", 3), bit("3", 31)])
    raised, cleared = d.update("W", 0)
    assert raised == [] and cleared == []
    raised, cleared = d.update("W", 0b1001)
    assert [a.number for a in raised] == ["1", "2"] and cleared == []
    raised, cleared = d.update("W", 0b1000)
    assert raised == [] and [a.number for a in cleared] == ["1"]
    raised, _ = d.update("W", -2 ** 31 + 8)          # DINT sign bit = bit 31
    assert [a.number for a in raised] == ["3"]
    assert d.active() == {"2", "3"}


def test_first_reading_raises_alarms_already_active():
    d = AlarmWordDecoder([bit("1", 0)])
    raised, _ = d.update("W", 1)
    assert [a.number for a in raised] == ["1"]
    raised, _ = d.update("W", 1)
    assert raised == []                              # same value again: nothing new


def test_value_digital_and_unknown():
    defs = [AlarmDef(number="12", text="Servo", tag="Code", bit=None, trigger="value", trigger_value="12"),
            AlarmDef(number="13", text="Jam", tag="Code", bit=None, trigger="value", trigger_value="13"),
            AlarmDef(number="Door", text="Door", tag="Door", bit=None, trigger="digital", trigger_value="InputFalse"),
            AlarmDef(number="Lvl", text="Level", tag="Lvl", bit=None, trigger="analog")]
    d = AlarmWordDecoder(defs)
    assert d.tags == {"Code", "Door"}                # analog alarms need limits: not decoded here
    assert [a.number for a in d.update("Code", 12)[0]] == ["12"]
    r, c = d.update("Code", 13.0)
    assert [a.number for a in r] == ["13"] and [a.number for a in c] == ["12"]
    assert [a.number for a in d.update("Door", False)[0]] == ["Door"]
    assert [a.number for a in d.update("Door", True)[1]] == ["Door"]
    assert d.update("Unknown", 5) == ([], [])
    assert d.update("Code", "garbage") == ([], [])   # unreadable value: no change


def test_bool_bit_tag():
    d = AlarmWordDecoder([AlarmDef(number="9", text="x", tag="B", bit=None, trigger="bit")])
    assert [a.number for a in d.update("B", True)[0]] == ["9"]
    assert [a.number for a in d.update("B", False)[1]] == ["9"]
