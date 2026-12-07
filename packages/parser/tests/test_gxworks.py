from pathlib import Path

import pytest

from parser.formats.mitsubishi_gx import GXParseError, parse_gxworks_csv

FIX = Path(__file__).parent / "fixtures"


def by_cat(result):
    return {d.catalog_number: d for d in result.devices}


def test_iqr_fixture():
    res = parse_gxworks_csv(FIX / "gx_iqr_utf8.csv")
    assert res.encoding_detected == "utf-8"
    assert [d.catalog_number for d in res.devices] == ["R04CPU", "RX40C7", "RY40NT5P", "RJ71EN71"]
    d = by_cat(res)
    assert all(x.vendor == "Mitsubishi Electric" for x in res.devices)
    assert d["R04CPU"].is_controller and d["R04CPU"].slot is None
    assert not d["RX40C7"].is_controller
    assert d["RX40C7"].slot == 0 and d["RX40C7"].address == "X0000"
    assert d["RY40NT5P"].address == "Y0010"
    assert d["RJ71EN71"].name == "RJ71EN71@3"
    assert res.warnings == []


def test_q_shift_jis_fixture():
    res = parse_gxworks_csv(FIX / "gx_q_sjis.csv")
    assert res.encoding_detected == "shift_jis"
    assert [d.catalog_number for d in res.devices] == ["Q03UDECPU", "QX40", "QY40P", "QJ71E71-100"]
    d = by_cat(res)
    assert d["Q03UDECPU"].is_controller
    assert d["QX40"].address == "X0000"  # bare hex + input type -> X prefix
    assert d["QY40P"].address == "Y0010"
    assert d["QJ71E71-100"].slot == 3


def test_accepts_str_path_bytes_and_text():
    p = FIX / "gx_iqr_utf8.csv"
    n = len(parse_gxworks_csv(p).devices)
    assert len(parse_gxworks_csv(str(p)).devices) == n
    assert len(parse_gxworks_csv(p.read_bytes()).devices) == n
    assert len(parse_gxworks_csv(p.read_text(encoding="utf-8")).devices) == n


def test_empty_slots_skipped_without_warning():
    csv = "Slot,Model Name,Start XY\n0,Empty,\n1,-,\n2,,\n3,QX10,X0000\n"
    res = parse_gxworks_csv(csv)
    assert [d.catalog_number for d in res.devices] == ["QX10"]
    assert res.warnings == []


def test_utf8_bom():
    data = b"\xef\xbb\xbf" + b"Slot,Model Name,Start XY\n0,QX10,X0000\n"
    res = parse_gxworks_csv(data)
    assert res.encoding_detected == "utf-8-sig"
    assert res.devices[0].catalog_number == "QX10"


def test_cp1252():
    data = "Slot,Model Name,Comment\n0,QX10,caf\xe9\n".encode("cp1252")
    res = parse_gxworks_csv(data)
    assert res.encoding_detected == "cp1252"
    assert len(res.devices) == 1


def test_tab_delimited():
    res = parse_gxworks_csv("Slot\tModel Name\tStart XY\n0\tQX10\tX0000\n")
    assert res.devices[0].address == "X0000"


def test_header_detected_late_and_unknown_columns_ignored():
    junk = "\n".join(f"note {i},,," for i in range(15))
    res = parse_gxworks_csv(f"{junk}\nFoo,Slot,Bar,Model Name\nx,0,y,FX5U-32MR/ES\n")
    d = res.devices[0]
    assert d.catalog_number == "FX5U-32MR/ES" and d.series is None
    assert d.is_controller


def test_header_beyond_20_lines_rejected():
    junk = "\n".join(f"note {i},,," for i in range(25))
    with pytest.raises(GXParseError):
        parse_gxworks_csv(f"{junk}\nSlot,Model Name\n0,QX10\n")


@pytest.mark.parametrize("model", ["Q06HCPU", "Q12PHCPU", "L02CPU", "L26CPU-BT", "R08CPU", "R16CPU", "R32CPU", "R120CPU", "FX5U-32MR/ES"])
def test_controller_prefixes(model):
    assert parse_gxworks_csv(f"Slot,Model Name\n0,{model}\n").devices[0].is_controller


def test_cpu_slot_marks_controller():
    assert parse_gxworks_csv("Slot,Model Name\nCPU,WEIRD1\n").devices[0].is_controller


def test_missing_slot_warns():
    res = parse_gxworks_csv("Slot,Model Name\n,QX10\n")
    assert len(res.warnings) == 1


@pytest.mark.parametrize("junk", [b"", b"   \n", b"hello world\nnothing here\n", b"\x00\x01\x02\xff\xfe", "a,b,c\n1,2,3\n"])
def test_garbage_raises(junk):
    with pytest.raises(GXParseError):
        parse_gxworks_csv(junk)


def test_missing_file():
    with pytest.raises(GXParseError):
        parse_gxworks_csv(FIX / "nope.csv")
