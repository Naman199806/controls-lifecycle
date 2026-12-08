"""Wiring sketch, bill of materials and PLC change note (brief 84). Deterministic, every check cited."""
from __future__ import annotations

from pathlib import Path

import pytest
from defusedxml import ElementTree as ET

from parser import analyze_logic
from rules import selection, spare_io, wiring

FIX = Path(__file__).parent / "fixtures" / "retrofit_cell.L5X"


@pytest.fixture(scope="module")
def report():
    lm = analyze_logic(FIX)
    return spare_io.find_spare_io(spare_io.cards_from_devices(lm.devices), spare_io.usage_from_logic(lm))


def card(report, name):
    return next(c for c in report.cards if c.name == name)


def typed(**kw):
    base = dict(catalog_number="SYN-TYPED-1", manufacturer="Generic", description="Typed sensor", output="pnp",
                supply_v=(10, 30), connector="m12_4", source="https://datasheets.example/generic/typed.pdf")
    base.update(kw)
    return wiring.SensorSpec(**base)


# ---- sensor ---------------------------------------------------------------------------------

def test_sensor_from_selection_catalog():
    s = wiring.sensor_from_catalog("SYN-IME18-08P")
    assert s.output == "pnp" and s.connector == "m12_4" and s.mounting == "m18_barrel"
    assert s.from_catalog and s.source.startswith("https://") and s.lifecycle_status == "Active"
    npn = wiring.sensor_from_catalog("SYN-PZ-CLRW", output="npn")
    assert npn.output == "npn"
    with pytest.raises(wiring.RetrofitInputError):
        wiring.sensor_from_catalog("SYN-PZ-CLRW", output="analog_current")      # not one of its outputs
    with pytest.raises(wiring.RetrofitInputError):
        wiring.sensor_from_catalog("SYN-NOPE")


def test_sensor_defaults_prefer_switching_output():
    s = wiring.sensor_from_catalog("SYN-DT35-TOF")       # pnp, io_link, analog_current, analog_voltage
    assert s.output == "pnp"


# ---- signal checks --------------------------------------------------------------------------

@pytest.mark.parametrize("card_name,output,ok", [
    ("DI_Slot1", "pnp", True),          # sinking input + PNP
    ("DI_Slot1", "npn", False),         # sinking input + NPN never switches
    ("DI_Slot6", "npn", True),          # sourcing input + NPN
    ("DI_Slot6", "pnp", False),
    ("DI_Slot1", "io_link", True),      # SIO mode switches PNP on pin 4
    ("AI_Slot3", "analog_current", True),
    ("AI_Slot3", "pnp", False),
    ("DO_Slot2", "pnp", False),         # an output card cannot read a sensor
])
def test_signal_check_is_deterministic_and_cited(report, card_name, output, ok):
    checks = wiring.check_signal(card(report, card_name), typed(output=output))
    sig = next(c for c in checks if c.rule == "signal")
    assert sig.passed is ok
    assert "IEC 61131-2" in sig.source and card(report, card_name).source in sig.source
    assert "pnp sensors" not in sig.detail and "npn sensors" not in sig.detail      # PNP/NPN keep their case


def test_sink_source_card_explains_the_common():
    c = spare_io.find_spare_io([spare_io.Card(name="IQ16", catalog_number="1769-IQ16", parent="Local", slot=1)],
                               spare_io.IoUsage(has_tag_data=True, source="t")).cards[0]
    sig = next(x for x in wiring.check_signal(c, typed(output="npn")) if x.rule == "signal")
    assert sig.passed and "+24 V" in sig.detail


def test_supply_check(report):
    low = wiring.check_signal(card(report, "DI_Slot1"), typed(supply_v=(5, 12)))
    sup = next(c for c in low if c.rule == "supply")
    assert sup.passed is False and "24" in sup.detail


# ---- pinout ---------------------------------------------------------------------------------

def test_m12_pnp_pinout_colours(report):
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed())
    wires = {w.colour_code: w for w in pack.sketch.wires}
    assert wires["BN"].pin == 1 and "+24 V" in wires["BN"].destination
    assert wires["BU"].pin == 3 and "0 V" in wires["BU"].destination
    assert wires["BK"].pin == 4 and wires["BK"].destination == "DI_Slot1 · Local:1:I.Data.2"
    assert wires["WH"].pin == 2 and wires["WH"].terminal is None            # spare pin, parked
    assert any("IEC 60947-5-2" in c for c in pack.sketch.citations)


def test_m8_3_pin_and_cable_sensors(report):
    m8 = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed(connector="m8_3"))
    assert sorted(w.pin for w in m8.sketch.wires) == [1, 3, 4]
    cable = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed(connector="cable"))
    assert {w.colour_code for w in cable.sketch.wires} == {"BN", "BU", "BK"}
    assert all(w.pin is None for w in cable.sketch.wires)


def test_analog_signal_pin_is_flagged_to_verify(report):
    pack = wiring.build_retrofit_pack(card(report, "AI_Slot3"), 1, typed(output="analog_current", connector="m12_5"))
    sig = next(w for w in pack.sketch.wires if w.purpose == "Signal")
    assert sig.colour_code == "WH" and sig.pin == 2 and "datasheet" in sig.note
    assert pack.signal_ok


# ---- pack -----------------------------------------------------------------------------------

def test_pack_header_terminals_and_notes(report):
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed(), machine_name="Capper 1")
    assert pack.header == wiring.HEADER
    assert pack.header.startswith("Draft for a qualified electrician")
    assert [w.terminal for w in pack.sketch.wires if w.terminal] == ["X-NEW:1", "X-NEW:2", "X-NEW:3"]
    assert "fuse" in pack.sketch.fusing_note.lower() and "drawing" in pack.sketch.fusing_note.lower()
    assert pack.signal_ok and pack.channel.status == "free" and not pack.warnings
    assert pack.policy_version == wiring.POLICY_VERSION


def test_used_channel_is_refused_and_out_of_range_too(report):
    with pytest.raises(wiring.RetrofitInputError, match="already used"):
        wiring.build_retrofit_pack(card(report, "DI_Slot1"), 0, typed())
    with pytest.raises(wiring.RetrofitInputError):
        wiring.build_retrofit_pack(card(report, "DI_Slot1"), 16, typed())


def test_verify_channel_warns(report):
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot4"), 0, typed())
    assert pack.channel.status == "verify" and any("verify on site" in w.lower() for w in pack.warnings)


def test_failed_check_still_draws_with_a_warning(report):
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed(output="npn"))
    assert pack.signal_ok is False and any("does not fit" in w.lower() for w in pack.warnings)


# ---- SVG ------------------------------------------------------------------------------------

def test_svg_is_valid_escaped_and_carries_the_header(report):
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2,
                                      typed(description='Sensor <"clear"> & co'), tag_name="New_PE_1")
    svg = wiring.render_svg(pack)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    text = " ".join(t.text or "" for t in root.iter() if t.tag.endswith("text"))
    assert "Draft for a qualified electrician" in text and "Verify against the machine's electrical drawings" in text
    assert "Local:1:I.Data.2" in text and "X-NEW:3" in text
    assert "<script" not in svg.lower()


# ---- bill of materials ----------------------------------------------------------------------

def test_bom_with_shelf_and_lifecycle(report):
    sensor = wiring.sensor_from_catalog("SYN-IME18-08P")
    site = selection.SiteContext(
        shelf=[selection.ShelfItem(catalog_number="SYN-IME18-08P", quantity=3, location="Main stores"),
               selection.ShelfItem(catalog_number="SYN-TB-2.5", quantity=40, location="Electrical")],
        installed=[selection.InstalledItem(catalog_number="SYN-IME18-08P", machine_name="Filler 2",
                                           lifecycle_status="end_of_life",
                                           lifecycle_source_url="https://vendor.example/notice/1")])
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, sensor, site=site)
    items = {b.item: b for b in pack.bom}
    assert list(items) == ["sensor", "cable", "bracket", "terminal_fused", "terminal"]
    assert items["sensor"].on_shelf_qty == 3 and items["sensor"].shelf_locations == ["Main stores"]
    assert items["sensor"].lifecycle_status == "End of life" and items["sensor"].lifecycle_from == "plant record"
    assert items["sensor"].lifecycle_source == "https://vendor.example/notice/1"
    assert items["cable"].catalog_number == "SYN-CBL-M12A4-5M"
    assert items["bracket"].make_option == "/cad?template=l_bracket&size=M18"
    assert items["terminal"].qty == 2 and items["terminal"].on_shelf_qty == 40
    assert items["terminal_fused"].qty == 1 and items["terminal_fused"].on_shelf_qty == 0
    assert all(b.source.startswith("http") for b in pack.bom)


def test_bom_without_mounting_or_connector_cable(report):
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed(connector="cable"))
    assert [b.item for b in pack.bom] == ["sensor", "terminal_fused", "terminal"]


# ---- PLC change note ------------------------------------------------------------------------

def test_plc_note_rockwell_alias_documentation_only(report):
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed(), tag_name="Cap_Height_OK")
    note = pack.plc_note
    assert note.documentation_only is True
    assert note.tag_name == "Cap_Height_OK" and note.address == "Local:1:I.Data.2"
    assert "Documentation only" in note.text and "Alias for: Local:1:I.Data.2" in note.text
    assert "download" in note.text.lower()


def test_plc_note_default_tag_and_invalid_names(report):
    pack = wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed())
    assert pack.plc_note.tag_name == "New_Sensor_DI_Slot1_2"
    for bad in ("1abc", "has space", "a__b", "x" * 41, "trailing_"):
        with pytest.raises(wiring.RetrofitInputError):
            wiring.build_retrofit_pack(card(report, "DI_Slot1"), 2, typed(), tag_name=bad)


def test_plc_note_plain_vendor():
    c = spare_io.find_spare_io([spare_io.Card(name="DI_32", catalog_number="6ES7521-1BL00-0AB0", vendor="Siemens")],
                               None).cards[0]
    pack = wiring.build_retrofit_pack(c, 4, typed())
    assert "TIA Portal" in pack.plc_note.text and "DI_32 channel 4" in pack.plc_note.text
    assert pack.channel.status == "verify"
