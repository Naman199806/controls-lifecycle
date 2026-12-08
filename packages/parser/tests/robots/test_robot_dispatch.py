from pathlib import Path

import pytest

from parser.robots import ROBOT_EXTENSIONS, RobotParseError, parse_robot_file

FIX = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.mark.parametrize("name,kind", [
    ("robot_fanuc_pick.ls", "fanuc_ls"),
    ("robot_fanuc_summary.dg", "fanuc_ls"),
    ("robot_abb_main.mod", "abb_rapid"),
    ("robot_abb_system.xml", "abb_rapid"),
    ("robot_alarms_fanuc.csv", "robot_alarm_csv"),
])
def test_dispatch_by_extension(name, kind):
    r = parse_robot_file(name, (FIX / name).read_bytes())
    assert r.document_kind == kind
    assert isinstance(r.metadata(), dict) and r.metadata()["kind"] == kind


def test_extension_case_and_sys():
    data = (FIX / "robot_abb_main.mod").read_bytes()
    assert parse_robot_file("USER.SYS", data).document_kind == "abb_rapid"
    assert parse_robot_file("PICK.LS", (FIX / "robot_fanuc_pick.ls").read_bytes()).document_kind == "fanuc_ls"


def test_unsupported_extension():
    with pytest.raises(RobotParseError):
        parse_robot_file("x.tp", b"\x00")


def test_extensions_listed():
    assert {".ls", ".dg", ".mod", ".modx", ".sys"} <= set(ROBOT_EXTENSIONS)


def test_too_large(monkeypatch):
    import parser.robots.common as common

    monkeypatch.setattr(common, "MAX_TEXT_BYTES", 10)
    with pytest.raises(RobotParseError):
        parse_robot_file("a.ls", b"/PROG A\n/MN\n/END\n" * 3)


from hypothesis import given, settings
from hypothesis import strategies as st


@settings(max_examples=150, deadline=None)
@given(ext=st.sampled_from([".ls", ".dg", ".mod", ".sys", ".xml", ".csv"]),
       data=st.one_of(st.binary(max_size=400),
                      st.text(alphabet="/PROGMNDULE:;=[]!\n ,DIO0123abc\"'()", max_size=400).map(str.encode)))
def test_garbage_only_raises_typed_error(ext, data):
    try:
        r = parse_robot_file("f" + ext, data)
    except RobotParseError:
        return
    assert isinstance(r.metadata(), dict)
