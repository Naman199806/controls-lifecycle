"""Spare I/O finder (brief 84): free channels per card from the imported program, never guessed."""
from __future__ import annotations

from pathlib import Path

import pytest

from parser import Device, analyze_logic, normalize_catalog_number
from rules import spare_io
from rules.loader import RuleDataError

FIX = Path(__file__).parent / "fixtures" / "retrofit_cell.L5X"


@pytest.fixture(scope="module")
def logic():
    return analyze_logic(FIX)


@pytest.fixture(scope="module")
def report(logic):
    return spare_io.find_spare_io(spare_io.cards_from_devices(logic.devices), spare_io.usage_from_logic(logic))


def card(report, name):
    return next(c for c in report.cards if c.name == name)


def dev(name, cat, parent=None, slot=None, inhibited=False, controller=False, vendor="Siemens"):
    base, series = normalize_catalog_number(cat)
    return Device(name=name, catalog_number=base, series=series, raw_catalog_number=cat, vendor=vendor,
                  firmware=None, parent=parent, slot=slot, address=None, keying=None, inhibited=inhibited,
                  is_controller=controller)


# ---- module data ---------------------------------------------------------------------------

def test_module_catalog_loads_and_finds_series_variants():
    cat = spare_io.default_module_catalog()
    assert cat.synthetic is True and cat.version.startswith("io-modules-")
    spec = cat.find("1756-IB16/A")
    assert spec is not None and spec.signal == "DI" and spec.channels == 16 and spec.wiring == "sinking"
    assert spec.source.startswith("https://")
    assert cat.find("SYN-NOT-A-CARD") is None


def test_module_catalog_refuses_bad_data(tmp_path):
    p = tmp_path / "bad.yml"
    p.write_text("version: x\nsynthetic: true\nmodules:\n  - {catalog_number: A, vendor: Siemens, description: d, "
                 "signal: DI, channels: 0, voltage: '24 V DC', supply_v: [10, 30], wiring: sinking, address: plain, "
                 "source: 'https://x.example'}\n", encoding="utf-8")
    with pytest.raises(RuleDataError):
        spare_io.load_module_catalog(p)


@pytest.mark.parametrize("member,expected", [
    (".Data.5", 5), (".Data[1].3", 35), (".Pt05.Data", 5), (".Pt12Data", 12), (".Ch2Data", 2), (".Ch7.Data", 7),
    (".Data", None), ("", None), (".Fault", None),
])
def test_channel_of_member(member, expected):
    assert spare_io.channel_of(member) == expected


# ---- finding spare channels -----------------------------------------------------------------

def test_cards_from_devices_skips_the_controller(logic):
    names = [c.name for c in spare_io.cards_from_devices(logic.devices)]
    assert "Local" not in names and "DI_Slot1" in names


def test_used_free_and_alias_only_channels(report):
    di = card(report, "DI_Slot1")
    st = {ch.channel: ch for ch in di.channel_list}
    assert st[0].status == "used" and "MainProgram/Main rung 0" in st[0].used_by
    assert st[1].status == "used" and any("Cap_Present" in u for u in st[1].used_by)
    assert st[3].status == "used" and st[3].used_by == ["Alias Guard_Closed"]   # aliased, no logic: still taken
    assert st[2].status == "free" and st[2].address == "Local:1:I.Data.2"
    assert st[15].status == "used"
    assert (di.used, di.free, di.verify) == (4, 12, 0)
    assert di.wiring == "sinking" and "PNP" in di.wiring_label
    assert di.source.startswith("https://") and di.evidence == "tags"


def test_outputs_and_analog_addresses(report):
    do = card(report, "DO_Slot2")
    assert do.signal == "DO" and do.channel_list[0].status == "used" and do.channel_list[7].status == "used"
    assert do.channel_list[1].address == "Local:2:O.Data.1"
    ai = card(report, "AI_Slot3")
    assert ai.channel_list[0].status == "used" and ai.channel_list[0].used_by == ["Alias Torque_Raw"]
    assert ai.channel_list[1].status == "free" and ai.channel_list[1].address == "Local:3:I.Ch1Data"


def test_whole_word_access_is_verify_on_site_never_free(report):
    di4 = card(report, "DI_Slot4")
    assert di4.free == 0 and di4.verify == 16
    assert "whole input word" in di4.channel_list[0].reason


def test_inhibited_card_is_verify_on_site(report):
    di5 = card(report, "DI_Slot5")
    assert di5.free == 0 and di5.verify == 16 and "inhibited" in di5.channel_list[0].reason.lower()


def test_unknown_modules_are_listed_not_guessed(report):
    assert [u.name for u in report.unknown_modules] == ["Weigher"]
    assert all(c.name != "Weigher" for c in report.cards)


def test_suggestion_picks_first_free_compatible_channel(logic):
    cards, usage = spare_io.cards_from_devices(logic.devices), spare_io.usage_from_logic(logic)
    pnp = spare_io.find_spare_io(cards, usage, want="DI", sensor_output="pnp").suggested
    assert (pnp.card, pnp.channel, pnp.address) == ("DI_Slot1", 2, "Local:1:I.Data.2")
    npn = spare_io.find_spare_io(cards, usage, want="DI", sensor_output="npn").suggested
    assert (npn.card, npn.channel) == ("DI_Slot6", 0)                       # the sourcing card
    ai = spare_io.find_spare_io(cards, usage, want="AI", sensor_output="analog_current").suggested
    assert (ai.card, ai.channel) == ("AI_Slot3", 1)
    assert spare_io.find_spare_io(cards, usage, want="AO").suggested is None


def test_counts_and_note(report):
    assert report.counts.cards == 6 and report.counts.free == 12 + 14 + 7 + 16 and report.counts.verify == 32
    assert "verify on site" in report.note.lower()
    assert report.policy_version == spare_io.POLICY_VERSION


def test_no_tag_data_means_every_channel_is_verify():
    cards = spare_io.cards_from_devices([dev("PLC", "6ES7516-3AN02-0AB0", controller=True),
                                         dev("DI_32", "6ES7521-1BL00-0AB0", parent="PLC", slot=2)])
    rep = spare_io.find_spare_io(cards, None, want="DI", sensor_output="pnp")
    di = rep.cards[0]
    assert di.evidence == "none" and di.free == 0 and di.verify == 32
    assert di.channel_list[4].address == "DI_32 channel 4"
    assert "no tag or alias data" in di.channel_list[0].reason.lower()
    assert rep.suggested is None
    # A channel to verify can still be offered when nothing is known to be free
    assert rep.first_verify is not None and rep.first_verify.channel == 0


def test_remote_chassis_address():
    cards = [spare_io.Card(name="RIO_DI", catalog_number="1734-IB8", parent="Adapter_1", slot=1)]
    rep = spare_io.find_spare_io(cards, spare_io.IoUsage(has_tag_data=True, source="test"))
    assert rep.cards[0].channel_list[3].address == "Adapter_1:1:I.Data.3"
    assert rep.cards[0].free == 8
