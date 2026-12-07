from pathlib import Path

import pytest

from parser import L5XParseError, normalize_catalog_number, parse_l5x

FIXTURE = Path(__file__).parent / "fixtures" / "sample_controller.L5X"


def test_controller_details():
    result = parse_l5x(FIXTURE)
    assert result.controller_name == "Filler_Line3"
    assert result.processor_type == "1756-L61"
    assert result.controller_firmware == "20.011"
    assert result.software_revision == "20.01"


def test_all_modules_found():
    result = parse_l5x(FIXTURE)
    names = [d.name for d in result.devices]
    assert names == ["Filler_Line3", "ENET_1", "DI_Slot2", "DO_Slot3", "Filler_VFD"]
    assert result.warnings == []


def test_controller_flagged_and_unparented():
    controller = parse_l5x(FIXTURE).devices[0]
    assert controller.is_controller
    assert controller.parent is None
    assert controller.catalog_number == "1756-L61"


def test_slot_series_firmware_and_address():
    by_name = {d.name: d for d in parse_l5x(FIXTURE).devices}
    enet = by_name["ENET_1"]
    assert (enet.catalog_number, enet.series, enet.slot) == ("1756-ENBT", "A", 1)
    assert enet.firmware == "6.001"
    assert enet.address == "192.168.1.11"

    drive = by_name["Filler_VFD"]
    assert drive.parent == "ENET_1"
    assert drive.slot is None
    assert drive.address == "192.168.1.50"


def test_inhibited_and_keying():
    by_name = {d.name: d for d in parse_l5x(FIXTURE).devices}
    assert by_name["DO_Slot3"].inhibited is True
    assert by_name["DO_Slot3"].keying == "Disabled"
    assert by_name["DI_Slot2"].inhibited is False


def test_parses_from_bytes_and_string():
    raw = FIXTURE.read_bytes()
    assert len(parse_l5x(raw).devices) == 5
    assert len(parse_l5x(raw.decode("utf-8")).devices) == 5


def test_rejects_non_l5x():
    with pytest.raises(L5XParseError):
        parse_l5x("<Project><Item/></Project>")


def test_rejects_routine_only_export():
    with pytest.raises(L5XParseError):
        parse_l5x('<RSLogix5000Content TargetType="Routine"><Programs/></RSLogix5000Content>')


def test_blocks_entity_expansion():
    evil = (
        '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
        '<RSLogix5000Content><Controller Name="&b;"/></RSLogix5000Content>'
    )
    with pytest.raises(Exception):
        parse_l5x(evil)


@pytest.mark.parametrize("raw,expected", [
    ("1756-L61/B", ("1756-L61", "B")),
    (" 1756-en2t / d ", ("1756-EN2T", "D")),
    ("1756-IB16 Series A", ("1756-IB16", "A")),
    ("1756-IB16 SER A", ("1756-IB16", "A")),
    ("FX3U-32MR/ES", ("FX3U-32MR/ES", None)),
    ("6ES7 315-2AG10-0AB0", ("6ES7315-2AG10-0AB0", None)),
])
def test_normalize_catalog_number(raw, expected):
    assert normalize_catalog_number(raw) == expected
