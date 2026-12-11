"""Brief 163: what real exports need from the MES importer. Synthetic rows shaped like the public brick-plant
(Evocon) stop log: a third stop class, machine names in any script, and the common stop-log headers."""
from __future__ import annotations

import pytest

from parser.mes import LineRef, MachineRef, MesMatcher, import_mes, name_key, stop_class

# ---- 1. stop class ------------------------------------------------------------------------------------------

# The label set of the brick-plant stop log: (label, planned, oee_loss).
BRICK_LABELS = [
    ("Unplanned", False, True),
    ("Planned - Not included in OEE", True, False),
    ("Planned - Included in OEE", True, True),
]


@pytest.mark.parametrize("label,planned,oee_loss", BRICK_LABELS + [
    ("PLANNED - NOT INCLUDED IN OEE", True, False),
    ("planned-included in oee", True, True),
    ("Planned (excluded from OEE)", True, False),
    ("Planned", True, False),
    ("Changeover", True, False),
    ("", False, True),
    ("N", False, True),
    ("Unplanned - Included in OEE", False, True),
])
def test_stop_class_labels(label, planned, oee_loss):
    assert stop_class(label) == (planned, oee_loss)


def test_unknown_stop_class_label_is_refused():
    with pytest.raises(ValueError):
        stop_class("sometimes")


HEAD = "Date,Product code,Stop group,Stop,Stop type,Stop Location,Extra text,Stop start time,Stop end time,Stop duration (min)"


def _log(*rows: str) -> bytes:
    return ("\n".join((HEAD, *rows)) + "\n").encode()


def _row(start: str, end: str, minutes: str, kind: str, where: str = "CUTTER", stop: str = "MECHANICAL FAILURE",
         group: str = "FAILURE") -> str:
    return f"2025-10-01,KK200,{group},{stop},{kind},{where},-,2025-10-01 {start},2025-10-01 {end},{minutes}"


def test_downtime_events_carry_the_stop_class():
    r = import_mes(_log(_row("08:00", "08:04", "3.8", "Unplanned"),
                        _row("09:00", "09:20", "20", "Planned - Included in OEE", stop="CLEANING"),
                        _row("10:00", "11:00", "60", "Planned - Not included in OEE", stop="BREAK")))
    assert not r.rejected
    assert [(e.planned, e.oee_loss) for e in r.events] == [(False, True), (True, True), (True, False)]


def test_oee_loss_defaults_to_not_planned():
    from datetime import datetime, timezone

    from parser.mes import DowntimeEvent

    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    common = dict(start=t, end=t, machine_ref="M", line_ref=None, reason_code=None, reason_text=None, source_row=2)
    assert DowntimeEvent(planned=True, **common).oee_loss is False
    assert DowntimeEvent(planned=False, **common).oee_loss is True
    assert DowntimeEvent(planned=True, oee_loss=True, **common).oee_loss is True


# ---- 3. common stop-log headers -----------------------------------------------------------------------------

def test_evocon_headers_are_mapped_without_a_column_map():
    r = import_mes(_log(_row("08:00", "08:04", "3.8", "Unplanned")))
    assert r.kind == "downtime"
    assert r.column_map["start"] == "Stop start time"
    assert r.column_map["end"] == "Stop end time"
    assert r.column_map["duration_minutes"] == "Stop duration (min)"
    assert r.column_map["machine_ref"] == "Stop Location"
    assert r.column_map["reason_text"] == "Stop"
    assert r.column_map["planned"] == "Stop type"
    assert r.column_map["reason_group"] == "Stop group"
    assert r.column_map["product"] == "Product code"
    e = r.events[0]
    assert (e.machine_ref, e.reason_text, e.reason_group, e.product) == ("CUTTER", "MECHANICAL FAILURE", "FAILURE",
                                                                          "KK200")
    assert e.duration_minutes == 3.8


def test_plain_location_header_is_the_machine():
    r = import_mes(b"Start,End,Location,Reason\n2026-01-01 08:00,2026-01-01 08:10,Dryer,Jam\n")
    assert r.column_map["machine_ref"] == "Location"
    assert r.events[0].machine_ref == "Dryer"


# ---- 2. machine names in any script -------------------------------------------------------------------------

def _matcher(*names: str) -> MesMatcher:
    return MesMatcher([MachineRef(f"m{i}", n, None, "L1") for i, n in enumerate(names)], [LineRef("L1", "Line 1")])


@pytest.mark.parametrize("machines,ref,want", [
    # Greek: upper case drops the tonos; the export may write either.
    (("Ξηραντήριο", "Κοπτικό"), "ΞΗΡΑΝΤΗΡΙΟ", "Ξηραντήριο"),
    (("Ξηραντήριο", "Κοπτικό"), "κοπτικο", "Κοπτικό"),
    (("Ξηραντήριο 1", "Ξηραντήριο 2"), "ΞΗΡΑΝΤΗΡΙΟ 2", "Ξηραντήριο 2"),
    # Cyrillic
    (("Пресс 1", "Сушилка"), "ПРЕСС 1", "Пресс 1"),
    (("Пресс 1", "Сушилка"), "сушилка", "Сушилка"),
    # German: ß and umlauts
    (("Größenprüfung", "Füller"), "GRÖSSENPRÜFUNG", "Größenprüfung"),
    (("Größenprüfung", "Füller"), "fuller", "Füller"),
    # Turkish: dotted capital İ and dotless ı
    (("Kırıcı", "Değirmen"), "KIRICI", "Kırıcı"),
    (("İstif robotu", "Değirmen"), "istif robotu", "İstif robotu"),
    (("İstif robotu", "Değirmen"), "DEĞİRMEN", "Değirmen"),
])
def test_machine_names_in_any_script(machines, ref, want):
    m = _matcher(*machines)
    got = m.match(ref, None)
    assert got.machine_id is not None, got.reason
    assert machines[int(got.machine_id[1:])] == want


def test_exact_unicode_name_matches_even_when_the_latin_key_is_empty():
    # Two Greek machines once both normalised to "" and tied: never matched (finding 3 of brief 160).
    m = _matcher("ΞΗΡΑΝΤΗΡΙΟ", "ΚΟΠΤΙΚΟ")
    assert m.match("ΚΟΠΤΙΚΟ", None).machine_id == "m1"
    assert m.match("Κοπτικό", None).machine_id == "m1"
    assert m.match("Φούρνος", None).machine_id is None


def test_accents_count_only_when_two_machines_differ_by_accent_alone():
    m = _matcher("Presse", "Pressé")
    assert m.match("Pressé", None).machine_id == "m1"
    assert m.match("presse", None).machine_id == "m0"
    assert m.match("PRESSÉ", None).machine_id == "m1"
    # Neither spelling: an accent-free key that fits both is never guessed.
    m2 = _matcher("Pressé", "Préssé")
    got = m2.match("PRESSE", None)
    assert got.machine_id is None and "2 machines" in got.reason


def test_name_key():
    assert name_key("ΞΗΡΑΝΤΗΡΙΟ  1") == name_key("Ξηραντήριο 1")
    assert name_key("Straße") == name_key("STRASSE")
    assert name_key("ｆｕｌｌ　width") == name_key("full width")      # NFKC
    assert name_key("Kırıcı") == name_key("KIRICI")
    assert name_key("Pressé", accents=True) != name_key("Presse", accents=True)
    assert name_key("Pressé") == name_key("Presse")


def test_latin_behaviour_is_unchanged():
    m = MesMatcher([MachineRef("a", "Cap press", "CAP-PRESS-01", "L1"), MachineRef("b", "Filler PLC cell", None, "L1")],
                   [LineRef("L1", "Line 1")])
    assert m.match("CAP-PRESS-01", None).method == "external_id"
    assert m.match("cap press", None).method == "normalized"
    assert m.match("Filler PLC cell 2", None).method == "token"
