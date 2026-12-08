from pathlib import Path

import pytest

from parser.robots import RobotParseError, parse_abb_rapid, parse_abb_system

FIX = Path(__file__).resolve().parents[1] / "fixtures"


def _main():
    return parse_abb_rapid((FIX / "robot_abb_main.mod").read_bytes(), filename="robot_abb_main.mod")


def test_module_routines():
    r = _main()
    assert r.document_kind == "abb_rapid" and r.devices == []
    s = r.summary
    assert s.vendor == "ABB" and s.module == "MainModule"
    kinds = {p.name: p.kind for p in s.programs}
    assert kinds == {"main": "procedure", "PickPart": "procedure", "PlacePart": "procedure",
                     "CalcOffset": "function", "trStop": "trap"}
    main = next(p for p in s.programs if p.name == "main")
    assert main.calls == ["PickPart", "PlacePart"]
    assert main.motion_count == 1
    place = next(p for p in s.programs if p.name == "PlacePart")
    assert place.calls == ["LogCycle"]


def test_module_io_tools_and_work_objects():
    s = _main().summary
    io = {sig.name: sig for sig in s.io}
    assert set(io) == {"diPartPresent", "doGripperClose", "diGripClosed", "doCycleDone", "diVacuumOk", "goPartType"}
    assert io["doGripperClose"].kind == "DO" and io["doGripperClose"].direction == "out"
    assert io["diVacuumOk"].kind == "DI" and io["diVacuumOk"].used_by == ["PickPart"]
    assert io["goPartType"].kind == "GO"
    assert s.tools == ["tGripper"] and s.work_objects == ["wobjConveyor"]
    assert s.called_routines == ["LogCycle", "PickPart", "PlacePart"]


def test_sys_module_and_comment_lines_ignored():
    src = b"MODULE BASE(SYSMODULE, NOSTEPIN)\n  PERS tooldata tool0:=[TRUE,[[0,0,0],[1,0,0,0]],[0.001,[0,0,0.001],[1,0,0,0],0,0,0]];\n  ! SetDO doIgnored, 1;\nENDMODULE\n"
    s = parse_abb_rapid(src, filename="BASE.sys").summary
    assert s.module == "BASE" and s.tools == ["tool0"] and s.io == [] and s.programs == []


@pytest.mark.parametrize("data", [b"", b"PROC x()\nENDPROC\n", b"\x00\xffbin"])
def test_rapid_rejects_non_modules(data):
    with pytest.raises(RobotParseError):
        parse_abb_rapid(data)


def test_system_summary_devices():
    r = parse_abb_system((FIX / "robot_abb_system.xml").read_bytes())
    assert r.document_kind == "abb_rapid"
    ctl = next(d for d in r.devices if d.is_controller)
    assert ctl.vendor == "ABB" and ctl.name == "CELL4_R2 controller"
    assert ctl.raw_catalog_number == "IRC5" and ctl.firmware == "6.15.02"
    boards = [d for d in r.devices if not d.is_controller]
    assert [(b.name, b.raw_catalog_number) for b in boards] == [
        ("CELL4_R2 d652", "DSQC 652"), ("CELL4_R2 PN_Internal_Device", "PROFINET Internal Device")]
    assert r.summary.robot_model == "IRB 6700-200/2.60"


def test_system_summary_rejects_entities():
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><SystemInfo>&a;</SystemInfo>'
    with pytest.raises(RobotParseError):
        parse_abb_system(evil)


def test_system_summary_rejects_other_xml():
    with pytest.raises(RobotParseError):
        parse_abb_system(b"<Root><Thing/></Root>")
