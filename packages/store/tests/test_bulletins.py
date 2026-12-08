"""store.bulletins pure rules (brief 108): validation, alert text, text facts, the matching rule, CSV parsing.
No database."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

import pytest

from store import bulletins as sb
from store.errors import StoreInvalidInput


def bulletin(**kw) -> sb.Bulletin:
    d = dict(id=uuid.uuid4(), source="manual", oem_publication_id=None, oem="Krones", model="FX-200",
             title="SB-12 servo firmware", summary=None, action=None, url=None, severity="advisory",
             published_on=None, firmware_fix=None, part_numbers=(), fault_codes=(),
             created_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
    d.update(kw)
    return sb.Bulletin(**d)


def test_clean_normalizes_parts_and_codes():
    c = sb.clean(sb.BulletinIn(oem=" Krones ", title=" SB-12 ", model="FX-200", severity="URGENT",
                               part_numbers=["1756-l73 / b", "1756-L73", " "], fault_codes="f-214; F214 ;E 9",
                               published_on="2026-10-02", url="https://krones.example/sb12"))
    assert c["part_numbers"] == ["1756-L73"] and c["fault_codes"] == ["F214", "E9"]
    assert c["severity"] == "urgent" and c["published_on"] == date(2026, 10, 2) and c["oem"] == "Krones"


@pytest.mark.parametrize("kw, field", [
    (dict(oem="", title="x", model="m"), "oem"),
    (dict(oem="K", title="", model="m"), "title"),
    (dict(oem="K", title="x"), "model"),                                       # names neither model nor parts
    (dict(oem="K", title="x", model="m", url="http://plain.example"), "url"),
    (dict(oem="K", title="x", model="m", severity="panic"), "severity"),
    (dict(oem="K", title="x", model="m", published_on="next week"), "published_on"),
    (dict(oem="K", title="x", model="m", part_numbers=["A"] * 0 + [f"P-{i}" for i in range(201)]), "part_numbers"),
])
def test_clean_refuses_bad_rows(kw, field):
    with pytest.raises(StoreInvalidInput) as e:
        sb.clean(sb.BulletinIn(**kw))
    assert e.value.details["field"] == field


def test_alert_text_says_what_the_bulletin_fixes():
    assert sb.alert_text(bulletin(firmware_fix="2.1", fault_codes=("F214",))) == "Bulletin: firmware 2.1 fixes fault F214"
    assert sb.alert_text(bulletin(fault_codes=("F214", "F215"))) == "Bulletin: SB-12 servo firmware fixes faults F214, F215"
    assert sb.alert_text(bulletin(firmware_fix="3.0")) == "Bulletin: firmware 3.0 · SB-12 servo firmware"
    assert sb.alert_text(bulletin()) == "Bulletin: SB-12 servo firmware"
    assert sb.alert_text(bulletin(fault_codes=tuple(f"F{i}" for i in range(5)))).endswith("F0, F1, F2 +2 more")
    assert len(sb.alert_text(bulletin(title="x" * 400))) == sb.MAX_ALERT


def test_facts_from_text_reads_firmware_and_fault_codes_with_a_fixed_pattern():
    fw, codes = sb.facts_from_text("Servo drive firmware 2.1", "Fixes fault F214 and alarm E-101 at start-up.")
    assert fw == "2.1" and codes == ["F214", "E101"]
    assert sb.facts_from_text("Bearing lot 7 wears early", None) == (None, [])


def test_find_matches_by_model_and_by_part():
    b1 = bulletin(model="fx-200 ", oem="KRONES")
    b2 = bulletin(model=None, oem="Rockwell Automation", part_numbers=("1756-L73",), title="L73 firmware")
    machines = [sb.MachineFact("m1", "Filler 3", "Krones", "FX-200"), sb.MachineFact("m2", "Filler 4", "Krones", "FX-300"),
                sb.MachineFact("m3", "Press", None, None)]
    devices = [sb.DeviceFact("d2", "m3", "1756-L73"), sb.DeviceFact("d1", "m3", "1756-L73"),
               sb.DeviceFact("d3", "m2", "1756-L73")]
    got = sb.find_matches([b1, b2], machines, devices)
    pairs = {(x.bulletin_id, x.machine_id, x.matched_on, x.device_id) for x in got}
    assert pairs == {(str(b1.id), "m1", "model", None), (str(b2.id), "m3", "part", "d1"), (str(b2.id), "m2", "part", "d3")}
    assert all(x.alert_text.startswith("Bulletin:") for x in got)
    assert sb.find_matches([b1, b2], machines, devices) == got                                   # deterministic


def test_parse_csv_reads_lists_and_case_insensitive_headers():
    data = ("OEM,Model,Title,Part_Numbers,Fault_Codes,Firmware_Fix\n"
            "Krones,FX-200,SB-12,1756-L73|1756-IB16,F214;F215,2.1\n").encode()
    rows = sb.parse_csv(data)
    assert rows == [{"oem": "Krones", "model": "FX-200", "title": "SB-12", "part_numbers": "1756-L73|1756-IB16",
                     "fault_codes": "F214;F215", "firmware_fix": "2.1"}]
    c = sb.clean(sb._bulletin_in(rows[0]))
    assert c["part_numbers"] == ["1756-L73", "1756-IB16"] and c["fault_codes"] == ["F214", "F215"]
    with pytest.raises(StoreInvalidInput):
        sb.parse_csv(b"")


def test_keys_match_the_other_modules():
    from rules import fault_rank
    from store import oem

    for raw in ("f-214", " E 101 ", "x", "AL.016"):
        assert sb.code_key(raw) == fault_rank.code_key(raw) == (oem.code_key(raw) or None)
