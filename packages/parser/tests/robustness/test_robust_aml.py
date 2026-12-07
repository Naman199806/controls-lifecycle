"""AML variants: TIA V15-V19, several PROFINET IO systems, missing firmware, Unicode, deep nesting."""
from __future__ import annotations

import pytest

from parser import AMLParseError, normalize_catalog_number, parse_aml
from robust_builders import FIXTURES, aml_document, aml_element

V19 = FIXTURES / "robust_aml_v19_multi_iosystem.aml"


def _station(cpu_order: str) -> str:
    return aml_element("Rack_0", role="Rack", children=(
        aml_element("PLC_1", order=cpu_order, fw="V2.0", pos="1", ip="192.168.0.1")
        + aml_element("DI_1", order="6ES7 521-1BL00-0AB0", pos="2")
    ))


@pytest.mark.parametrize("tia,schema,namespace", [
    ("V15", "2.15", False), ("V15.1", "2.15", False), ("V16", "2.15", False),
    ("V17", "3.0", True), ("V18", "3.0", True), ("V19", "3.0", True),
])
def test_tia_v15_to_v19_schema_layouts(tia, schema, namespace):
    doc = aml_document(_station("6ES7 513-1AL02-0AB0"), namespace=namespace, schema=schema,
                       project=f"Line_{tia}")
    result = parse_aml(doc)
    assert result.project_name == f"Line_{tia}"
    assert [(d.name, d.catalog_number, d.is_controller) for d in result.devices] == [
        ("PLC_1", "6ES7513-1AL02-0AB0", True), ("DI_1", "6ES7521-1BL00-0AB0", False)]
    assert result.devices[0].address == "192.168.0.1"
    assert result.devices[1].parent == "Rack_0"


def test_distributed_io_under_two_profinet_io_systems():
    result = parse_aml(V19)
    devices = {d.name: d for d in result.devices}
    assert result.project_name == "Förderanlage_Halle2"
    assert list(devices) == ["PLC_Halle2", "DI 16x24VDC BA_1", "IM_Förderband", "DI 8x24VDC ST_1",
                             "IM_搬送", "DQ 8x24VDC/0.5A ST_1"]
    # CPU has two PN interfaces; the first one found is its address
    assert devices["PLC_Halle2"].is_controller and devices["PLC_Halle2"].address == "10.10.1.1"
    assert devices["IM_Förderband"].address == "10.10.1.21"
    assert devices["IM_搬送"].address == "10.10.2.21"
    # Subnets and IO systems are not devices
    assert not any(d.name.startswith(("PN/IE", "PROFINET IO")) for d in result.devices)
    assert result.warnings == []


def test_missing_or_empty_firmware_is_none_or_from_type_identifier():
    devices = {d.name: d for d in parse_aml(V19).devices}
    assert devices["PLC_Halle2"].firmware == "V3.1"            # from TypeIdentifier
    assert devices["DI 16x24VDC BA_1"].firmware is None        # attribute absent
    assert devices["DQ 8x24VDC/0.5A ST_1"].firmware is None    # attribute present but empty


def test_unicode_names_survive_bytes_text_and_path_sources():
    expected = [d.name for d in parse_aml(V19).devices]
    assert [d.name for d in parse_aml(V19.read_bytes()).devices] == expected
    assert [d.name for d in parse_aml(V19.read_text(encoding="utf-8")).devices] == expected
    assert [d.name for d in parse_aml(str(V19)).devices] == expected


def test_utf16_encoded_export():
    doc = aml_document(_station("6ES7 513-1AL02-0AB0"), project="Línea_ñ")
    data = doc.replace('encoding="utf-8"', 'encoding="utf-16"').encode("utf-16")
    assert parse_aml(data).project_name == "Línea_ñ"


def test_text_source_with_bom_and_leading_whitespace():
    doc = aml_document(_station("6ES7 513-1AL02-0AB0"))
    assert len(parse_aml("﻿" + doc).devices) == 2
    assert len(parse_aml("\r\n" + doc).devices) == 2


def _nested(depth: int) -> str:
    inner = aml_element("Leaf", order="6ES7 131-6BF01-0BA0", pos="1")
    for i in range(depth):
        inner = f'<InternalElement Name="Folder_{i}" ID="f{i}">{inner}</InternalElement>'
    return aml_document(inner)


def test_deep_but_reasonable_nesting_parses():
    result = parse_aml(_nested(150))
    assert [d.name for d in result.devices] == ["Leaf"]


@pytest.mark.parametrize("depth", [1_500, 20_000])
def test_nesting_beyond_limit_raises_parse_error_not_recursion_error(depth):
    with pytest.raises(AMLParseError):
        parse_aml(_nested(depth))


@pytest.mark.parametrize("source", [
    "missing.aml", "bad\x00path.aml", "",
    b'<!DOCTYPE x [<!ENTITY a "b">]><CAEXFile>&a;</CAEXFile>',
])
def test_unreadable_or_unsafe_sources_raise_aml_parse_error(source):
    with pytest.raises(AMLParseError):
        parse_aml(source)


def test_every_catalog_number_is_normalized_in_fixture():
    for d in parse_aml(V19).devices:
        assert (d.catalog_number, d.series) == normalize_catalog_number(d.raw_catalog_number)
