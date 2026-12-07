"""L5X variants seen in the field: v20-v36 schemas, GuardLogix, CompactLogix, Flex/POINT, generic modules."""
from __future__ import annotations

import pytest

from parser import L5XParseError, normalize_catalog_number, parse_l5x
from robust_builders import FIXTURES, l5x_document, l5x_module


def _by_name(result):
    return {(d.parent, d.name): d for d in result.devices}


@pytest.mark.parametrize("version", ["20.01", "20.04", "24.00", "28.00", "30.00", "31.02", "32.01",
                                     "33.00", "34.01", "35.00", "36.00"])
def test_software_revisions_v20_to_v36(version):
    major = version.split(".")[0]
    doc = l5x_document([l5x_module("DI_1", "1756-IB16/A", "Local", slot="1")],
                       software_revision=version, major=major, minor="11")
    result = parse_l5x(doc)
    assert result.software_revision == version
    assert result.controller_firmware == f"{int(major)}.011"
    assert [d.catalog_number for d in result.devices] == ["1756-L83E", "1756-IB16"]
    assert result.devices[1].slot == 1 and result.devices[1].series == "A"


def test_missing_software_revision_and_minor_rev():
    doc = l5x_document([]).replace(' SoftwareRevision="33.00"', "").replace(' MinorRev="11"', "")
    result = parse_l5x(doc)
    assert result.software_revision is None
    assert result.controller_firmware == "33"


def test_guardlogix_safety_controller_partner_and_safety_io():
    result = parse_l5x(FIXTURES / "robust_l5x_v20_guardlogix.L5X")
    devices = {d.name: d for d in result.devices}
    ctrl = devices["Press_Safety"]
    assert ctrl.is_controller and ctrl.catalog_number == "1756-L73S" and ctrl.firmware == "20.013"
    assert devices["Local:Partner"].catalog_number == "1756-LSP" and devices["Local:Partner"].slot == 1
    adapter = devices["POINT_Safety"]
    assert adapter.address == "10.1.1.30" and adapter.parent == "ENET_Safety"
    safe_in = devices["SafeIn_1"]
    assert (safe_in.catalog_number, safe_in.series, safe_in.parent, safe_in.slot) == (
        "1734-IB8S", "A", "POINT_Safety", 1)
    assert devices["SafeOut_2"].slot == 2
    assert result.warnings == []


def test_compactlogix_5380_embedded_ports_generic_and_catalogless_modules():
    result = parse_l5x(FIXTURES / "robust_l5x_v36_compactlogix.L5X")
    devices = {d.name: d for d in result.devices}
    ctrl = devices["Wrap_CLX"]
    assert ctrl.is_controller and ctrl.catalog_number == "5069-L320ER" and ctrl.firmware == "36.011"
    assert ctrl.address == "192.168.20.1"  # last non-upstream Ethernet port wins (dual-IP mode)
    assert devices["DI_1"].slot == 1 and devices["DO_2"].inhibited
    generic = devices["Barcode"]
    assert generic.catalog_number == "ETHERNET-MODULE" and generic.address == "192.168.10.40"
    # No catalog number (or only whitespace): skipped with a warning, never an empty-catalog Device.
    assert "Scale_ThirdParty" not in devices and "Blank_Catalog" not in devices
    assert any("Scale_ThirdParty" in w for w in result.warnings)
    assert any("Blank_Catalog" in w for w in result.warnings)


def test_compactlogix_1769_embedded_io_and_flex_adapters_with_duplicate_child_names():
    result = parse_l5x(FIXTURES / "robust_l5x_v28_compact_flex.L5X")
    devices = _by_name(result)
    assert devices[("Local", "Embedded_IO")].catalog_number == "EMBEDDEDIQ16"
    assert devices[("Local", "AI_2")].slot == 2
    # The same module name under two adapters must yield two devices, each under its own chassis
    a, b = devices[("Flex_A", "DI_Slot0")], devices[("Flex_B", "DI_Slot0")]
    assert a.slot == b.slot == 0 and a.catalog_number == b.catalog_number == "1794-IB16"
    assert len(result.devices) == 7


def test_third_party_vendor_is_kept_as_vendor_id():
    doc = l5x_document([l5x_module("Gateway", "AB7007", "Local", ip="10.0.0.9", vendor="283")])
    gateway = parse_l5x(doc).devices[1]
    assert gateway.vendor == "vendor:283" and gateway.address == "10.0.0.9"


@pytest.mark.parametrize("major,minor,expected", [
    ("20", "011", "20.011"), ("20", "", "20"), ("", "5", None), ("V20", "1", "V20.1"),
    ("²", "1", "².1"), ("20", "١", "20.001"),
])
def test_odd_revision_numbers_never_crash(major, minor, expected):
    doc = l5x_document([l5x_module("M", "1756-IB16", "Local", slot="1", major=major, minor=minor)])
    assert parse_l5x(doc).devices[1].firmware == expected


@pytest.mark.parametrize("slot,expected_slot,expected_address", [
    ("3", 3, None), ("²", None, "²"), ("A", None, "A"),
])
def test_odd_slot_addresses_never_crash(slot, expected_slot, expected_address):
    module = parse_l5x(l5x_document([l5x_module("M", "1756-IB16", "Local", slot=slot)])).devices[1]
    assert (module.slot, module.address) == (expected_slot, expected_address)


def test_text_source_with_bom_and_leading_whitespace():
    doc = l5x_document([])
    assert parse_l5x("﻿" + doc).controller_name == "Synth"
    assert parse_l5x("\n  " + doc).controller_name == "Synth"
    assert parse_l5x(b"\xef\xbb\xbf" + doc.encode()).controller_name == "Synth"


@pytest.mark.parametrize("source", [
    "does/not/exist.L5X",
    "bad\x00path.L5X",
    b'<!DOCTYPE x [<!ENTITY a "b">]><RSLogix5000Content>&a;</RSLogix5000Content>',
    b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><RSLogix5000Content>&e;</RSLogix5000Content>',
    "",
    b"",
])
def test_unreadable_or_unsafe_sources_raise_l5x_parse_error(source):
    with pytest.raises(L5XParseError):
        parse_l5x(source)


def test_every_catalog_number_is_normalized_in_fixtures():
    for name in ("robust_l5x_v20_guardlogix.L5X", "robust_l5x_v36_compactlogix.L5X",
                 "robust_l5x_v28_compact_flex.L5X"):
        for d in parse_l5x(FIXTURES / name).devices:
            assert (d.catalog_number, d.series) == normalize_catalog_number(d.raw_catalog_number)
