from pathlib import Path

import pytest

from parser.formats.siemens_aml import AMLParseError, AMLResult, parse_aml
from parser.core.device import Device

FIXTURE = Path(__file__).parent / "fixtures" / "s7_1500_line4.aml"

EXPECTED_NAMES = [
    "PLC_Line4",
    "DI 32x24VDC HF_1",
    "DQ 32x24VDC/0.5A HF_1",
    "IM_Infeed",
    "DI 8x24VDC ST_1",
]


def _by_name(result: AMLResult) -> dict[str, Device]:
    return {d.name: d for d in result.devices}


def test_project_name_and_device_count():
    result = parse_aml(FIXTURE)
    assert result.project_name == "Packaging_Line4"
    assert [d.name for d in result.devices] == EXPECTED_NAMES
    assert all(isinstance(d, Device) for d in result.devices)
    assert result.warnings == []


def test_all_devices_are_siemens():
    assert {d.vendor for d in parse_aml(FIXTURE).devices} == {"Siemens"}


def test_cpu_detection():
    devices = _by_name(parse_aml(FIXTURE))
    assert [n for n, d in devices.items() if d.is_controller] == ["PLC_Line4"]


def test_cpu_catalog_firmware_slot_and_ip():
    cpu = _by_name(parse_aml(FIXTURE))["PLC_Line4"]
    assert cpu.catalog_number == "6ES7515-2AM01-0AB0"
    assert cpu.raw_catalog_number == "6ES7 515-2AM01-0AB0"
    assert cpu.series is None
    assert cpu.firmware == "V2.9"
    assert cpu.slot == 1
    assert cpu.address == "192.168.0.1"


def test_rack_modules_slots():
    devices = _by_name(parse_aml(FIXTURE))
    assert devices["DI 32x24VDC HF_1"].slot == 2
    assert devices["DI 32x24VDC HF_1"].catalog_number == "6ES7521-1BL00-0AB0"
    assert devices["DI 32x24VDC HF_1"].firmware == "V2.2"
    assert devices["DI 32x24VDC HF_1"].address is None
    assert devices["DQ 32x24VDC/0.5A HF_1"].slot == 3


def test_type_identifier_order_number():
    dq = _by_name(parse_aml(FIXTURE))["DQ 32x24VDC/0.5A HF_1"]
    assert dq.raw_catalog_number == "6ES7 522-1BL01-0AB0"
    assert dq.catalog_number == "6ES7522-1BL01-0AB0"
    assert dq.firmware == "V1.1"


def test_et200sp_interface_and_module():
    devices = _by_name(parse_aml(FIXTURE))
    im = devices["IM_Infeed"]
    assert im.catalog_number == "6ES7155-6AU01-0BN0"
    assert im.address == "192.168.0.20"
    assert im.slot == 0
    assert im.firmware == "V4.2"
    assert im.is_controller is False

    di = devices["DI 8x24VDC ST_1"]
    assert di.slot == 1
    assert di.address is None


def test_parent_links():
    devices = _by_name(parse_aml(FIXTURE))
    assert devices["PLC_Line4"].parent == "Rack_0"
    assert devices["DI 32x24VDC HF_1"].parent == "Rack_0"
    assert devices["DQ 32x24VDC/0.5A HF_1"].parent == "Rack_0"
    assert devices["IM_Infeed"].parent == "Rack_ET200SP"
    assert devices["DI 8x24VDC ST_1"].parent == "Rack_ET200SP"


def test_nested_module_parent_is_nearest_device():
    xml = """<CAEXFile><InstanceHierarchy Name="P">
      <InternalElement Name="Head">
        <Attribute Name="OrderNumber"><Value>6ES7 155-6AU01-0BN0</Value></Attribute>
        <InternalElement Name="Sub">
          <Attribute Name="OrderNumber"><Value>6ES7 131-6BF01-0BA0</Value></Attribute>
        </InternalElement>
      </InternalElement>
    </InstanceHierarchy></CAEXFile>"""
    devices = _by_name(parse_aml(xml))
    assert devices["Head"].parent is None
    assert devices["Sub"].parent == "Head"


def test_parses_from_bytes_and_string():
    raw = FIXTURE.read_bytes()
    assert [d.name for d in parse_aml(raw).devices] == EXPECTED_NAMES
    assert [d.name for d in parse_aml(raw.decode("utf-8")).devices] == EXPECTED_NAMES
    assert [d.name for d in parse_aml(str(FIXTURE)).devices] == EXPECTED_NAMES


def test_caex3_namespace_is_accepted():
    xml = """<CAEXFile xmlns="http://www.dke.de/CAEX" SchemaVersion="3.0">
      <SourceDocumentInformation ProjectTitle="NS_Project" OriginName="TIA Portal" />
      <InstanceHierarchy Name="IH">
        <InternalElement Name="PLC_1">
          <Attribute Name="OrderNumber"><Value>6ES7 513-1AL02-0AB0</Value></Attribute>
          <Attribute Name="IPAddress"><Value>10.0.0.5</Value></Attribute>
        </InternalElement>
      </InstanceHierarchy></CAEXFile>"""
    result = parse_aml(xml)
    assert result.project_name == "NS_Project"
    cpu = result.devices[0]
    assert cpu.is_controller is True
    assert cpu.address == "10.0.0.5"
    assert result.warnings == []


def test_cpu_rule_needs_cpu_marker_outside_51x():
    xml = """<CAEXFile><InstanceHierarchy Name="P">
      <InternalElement Name="CPU 315-2 PN/DP">
        <Attribute Name="OrderNumber"><Value>6ES7 315-2EH14-0AB0</Value></Attribute>
      </InternalElement>
      <InternalElement Name="AI 8xU/I">
        <Attribute Name="OrderNumber"><Value>6ES7 531-7KF00-0AB0</Value></Attribute>
      </InternalElement>
      <InternalElement Name="PLC_416">
        <Attribute Name="OrderNumber"><Value>6ES7 416-3XR05-0AB0</Value></Attribute>
        <RoleRequirements RefBaseRoleClassPath="SiemensRoleLib/CPU" />
      </InternalElement>
    </InstanceHierarchy></CAEXFile>"""
    devices = _by_name(parse_aml(xml))
    assert devices["CPU 315-2 PN/DP"].is_controller is True
    assert devices["AI 8xU/I"].is_controller is False
    assert devices["PLC_416"].is_controller is True


def test_communication_child_address():
    xml = """<CAEXFile><InstanceHierarchy Name="P">
      <InternalElement Name="Drive_1">
        <Attribute Name="OrderNumber"><Value>6SL3 210-1KE11-8AF2</Value></Attribute>
        <Communication>
          <Attribute Name="IPAddress"><Value>192.168.0.50</Value></Attribute>
        </Communication>
      </InternalElement>
    </InstanceHierarchy></CAEXFile>"""
    result = parse_aml(xml)
    assert result.devices[0].address == "192.168.0.50"
    assert result.warnings == []


def test_rejects_non_caex():
    with pytest.raises(AMLParseError):
        parse_aml("<Project><Item/></Project>")
    with pytest.raises(AMLParseError):
        parse_aml(b"not xml at all <")
    assert issubclass(AMLParseError, ValueError)


def test_entity_expansion_blocked():
    bomb = """<?xml version="1.0"?>
<!DOCTYPE CAEXFile [
  <!ENTITY a "aaaaaaaaaa">
  <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">
  <!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">
]>
<CAEXFile><InstanceHierarchy Name="&c;" /></CAEXFile>"""
    with pytest.raises(AMLParseError):
        parse_aml(bomb)


def test_unknown_element_produces_warning():
    xml = """<CAEXFile><InstanceHierarchy Name="P">
      <InternalElement Name="PLC_1">
        <Attribute Name="OrderNumber"><Value>6ES7 515-2AM01-0AB0</Value></Attribute>
        <VendorBlob Kind="mystery" />
      </InternalElement>
    </InstanceHierarchy></CAEXFile>"""
    result = parse_aml(xml)
    assert len(result.devices) == 1
    assert any("VendorBlob" in w for w in result.warnings)


def test_bad_values_warn_instead_of_crashing():
    xml = """<CAEXFile><InstanceHierarchy Name="P">
      <InternalElement Name="DI_1">
        <Attribute Name="OrderNumber"><Value>6ES7 521-1BL00-0AB0</Value></Attribute>
        <Attribute Name="PositionNumber"><Value>two</Value></Attribute>
      </InternalElement>
      <InternalElement Name="Blank">
        <Attribute Name="OrderNumber"><Value>  </Value></Attribute>
      </InternalElement>
    </InstanceHierarchy></CAEXFile>"""
    result = parse_aml(xml)
    assert [d.name for d in result.devices] == ["DI_1"]
    assert result.devices[0].slot is None
    assert len(result.warnings) == 2


def test_no_instance_hierarchy_warns():
    result = parse_aml("<CAEXFile SchemaVersion='2.15' />")
    assert result.devices == []
    assert result.warnings
