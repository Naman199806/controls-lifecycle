from pathlib import Path

import pytest

from parser.robots import RobotParseError, parse_fanuc_ls, parse_fanuc_summary

FIX = Path(__file__).resolve().parents[1] / "fixtures"


def test_ls_program_header_and_counts():
    r = parse_fanuc_ls((FIX / "robot_fanuc_pick.ls").read_bytes())
    assert r.document_kind == "fanuc_ls"
    assert r.devices == []  # programs describe logic, not hardware
    s = r.summary
    assert s.vendor == "FANUC"
    (p,) = s.programs
    assert p.name == "PICK_PART" and p.kind == "program"
    assert p.comment == "Pick from infeed"
    assert p.line_count == 16
    assert p.motion_count == 3  # J, L and one C instruction spread over two lines
    assert p.user_frames == [1] and p.user_tools == [2]
    assert p.calls == ["CHECK_PART", "HEARTBEAT", "PLACE_PART"]
    assert "Synthetic pick routine" in p.comments


def test_ls_io_map_with_comments_and_direction():
    s = parse_fanuc_ls((FIX / "robot_fanuc_pick.ls").read_bytes()).summary
    io = {sig.name: sig for sig in s.io}
    assert set(io) == {"DI[101]", "DO[102]", "RI[1]", "RO[1]", "GO[3]"}
    assert io["DI[101]"].comment == "PART_PRESENT" and io["DI[101]"].direction == "in"
    assert io["DO[102]"].direction == "out" and io["DO[102]"].kind == "DO"
    assert io["DI[101]"].used_by == ["PICK_PART"]
    assert "R[5]" not in io  # registers are not I/O
    assert s.called_routines == ["CHECK_PART", "HEARTBEAT", "PLACE_PART"]


def test_ls_summary_to_dict_is_json_ready():
    import json

    d = parse_fanuc_ls((FIX / "robot_fanuc_pick.ls").read_bytes()).summary.to_dict()
    json.dumps(d)
    assert d["programs"][0]["name"] == "PICK_PART" and d["io_count"] == 5


def test_ls_accepts_text_and_crlf():
    text = (FIX / "robot_fanuc_pick.ls").read_text().replace("\n", "\r\n")
    assert parse_fanuc_ls(text.encode()).summary.programs[0].name == "PICK_PART"


@pytest.mark.parametrize("data", [b"", b"   \n", b"hello world\n", b"\x00\x01\x02binary"])
def test_ls_rejects_non_programs(data):
    with pytest.raises(RobotParseError) as e:
        parse_fanuc_ls(data)
    assert e.value.code == "PARSER_ROBOT_INVALID"


def test_ls_rejects_binary_tp():
    # A compiled .TP file is binary: only ASCII .LS exports are read.
    with pytest.raises(RobotParseError):
        parse_fanuc_ls(b"\x00\x00\x00\x10/PROG PICK\xff\xfe")


def test_ls_missing_end_warns_but_parses():
    data = b"/PROG  SHORT\n/MN\n   1:  DO[1]=ON ;\n"
    r = parse_fanuc_ls(data)
    assert r.summary.programs[0].name == "SHORT"
    assert any("/END" in w for w in r.warnings)


def test_controller_summary_devices():
    r = parse_fanuc_summary((FIX / "robot_fanuc_summary.dg").read_bytes())
    assert r.document_kind == "fanuc_ls"
    ctl = next(d for d in r.devices if d.is_controller)
    assert ctl.vendor == "FANUC"
    assert ctl.name == "CELL4_R1 controller"
    assert ctl.raw_catalog_number == "R-30iB Plus" and ctl.firmware == "V9.30P/18"
    boards = [d for d in r.devices if not d.is_controller]
    assert [b.raw_catalog_number for b in boards] == ["A03B-0819-C001", "A16B-3200-0521"]
    assert all(b.parent == ctl.name and b.vendor == "FANUC" for b in boards)
    assert [b.name for b in boards] == ["CELL4_R1 Process I/O MA", "CELL4_R1 Main board"]
    s = r.summary
    assert (s.controller_model, s.robot_model, s.software_version) == ("R-30iB Plus", "R-2000iC/165F", "V9.30P/18")
    assert s.robot_name == "CELL4_R1"


def test_summary_without_model_has_no_controller_device():
    r = parse_fanuc_summary(b"Robot Name: R9\nSoftware Version: V8.30P/40\n")
    assert r.devices == []
    assert r.summary.software_version == "V8.30P/40"
    assert any("controller model" in w for w in r.warnings)


def test_summary_rejects_unrelated_text():
    with pytest.raises(RobotParseError):
        parse_fanuc_summary(b"just some notes\nnothing here\n")
