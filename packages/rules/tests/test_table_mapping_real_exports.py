"""Brief 163: the table import on a stop log shaped like the public brick-plant (Evocon) export. Synthetic rows.

The fixed rules place every column by its header (no AI): Stop -> reason, Stop Location -> machine, Stop group
and Product code -> kept as notes; the stop type gives the third stop class; Greek machine names match.
"""
from __future__ import annotations

import pytest

from parser.tables import read_pasted
from rules import table_mapping as tm

HEAD = "Date\tProduct code\tStop group\tStop\tStop type\tStop Location\tExtra text\tStop start time\tStop end time\t" \
       "Stop duration (min)"
ROWS = [
    "2025-10-01\tKK200\tFAILURE\tMECHANICAL FAILURE\tUnplanned\tCUTTER\t-\t2025-10-01 08:00\t2025-10-01 08:04\t3.8",
    "2025-10-01\tKK200\tOPERATIONAL\tCLEANING\tPlanned - Included in OEE\tEXTRUDER PRESS\t-\t2025-10-01 09:00\t"
    "2025-10-01 09:20\t20",
    "2025-10-01\tKK200\tOPERATIONAL\tBREAK\tPlanned - Not included in OEE\tΞΗΡΑΝΤΗΡΙΟ\t-\t2025-10-01 10:00\t"
    "2025-10-01 11:00\t60",
]


def _table(rows=ROWS):
    return read_pasted("\n".join([HEAD, *rows]) + "\n").sheet(None)


def test_common_stop_log_headers_are_placed_by_header_words():
    t = _table()
    p = tm.propose_mapping(t, "stops", machines=["CUTTER", "EXTRUDER PRESS", "Ξηραντήριο"])
    fields = {c.header: (c.field, c.origin) for c in p.columns}
    assert fields["Stop"] == ("reason", "header")
    assert fields["Stop Location"] == ("machine", "header")
    assert fields["Stop group"] == (tm.NOTES, "header")
    assert fields["Product code"] == (tm.NOTES, "header")
    assert fields["Stop type"] == ("planned", "header")
    assert not p.unplaced and not p.missing
    why = {c.header: c.reason for c in p.columns}
    assert "reason category" in why["Stop group"] and "product" in why["Product code"]


@pytest.mark.parametrize("header,field", [("Location", "machine"), ("Stop location", "machine"),
                                          ("Stop", "reason"), ("Product", tm.NOTES), ("Reason group", tm.NOTES)])
def test_single_header_words(header, field):
    t = read_pasted(f"Start\tEnd\t{header}\n2026-01-01 08:00\t2026-01-01 08:10\tX1\n").sheet(None)
    p = tm.propose_mapping(t, "stops")
    assert {c.header: c.field for c in p.columns}[header] == field


def test_product_code_is_never_taken_for_a_fault_code():
    rows = [r for r in ROWS]  # one product code everywhere: the value rules once read it as a fault code
    p = tm.propose_mapping(_table(rows), "stops")
    assert {c.header: c.field for c in p.columns}["Product code"] == tm.NOTES


def test_converted_stops_carry_the_stop_class_and_notes():
    t = _table()
    p = tm.propose_mapping(t, "stops")
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"))
    assert [(s.planned, s.oee_loss) for s in conv.stops] == [(False, True), (True, True), (True, False)]
    first = conv.stops[0]
    assert (first.machine, first.reason) == ("CUTTER", "MECHANICAL FAILURE")
    assert "Stop group: FAILURE" in first.notes and "Product code: KK200" in first.notes
    ev = first.as_downtime_event("Line 1")
    assert (ev.planned, ev.oee_loss) == (False, True)
    assert conv.stops[1].as_downtime_event(None).oee_loss is True
    assert [r["oee_loss"] for r in tm.preview_rows(conv)] == [True, True, False]


@pytest.mark.parametrize("label,planned,oee_loss", [
    ("Unplanned", False, True), ("Planned - Not included in OEE", True, False),
    ("Planned - Included in OEE", True, True), ("Planned", True, False), ("", False, True),
    ("Programado", True, False), ("No planificado", False, True),
])
def test_read_stop_class(label, planned, oee_loss):
    assert tm.read_stop_class(label) == (planned, oee_loss)
    assert tm.read_planned(label) is planned


# ---- machine names in any script ----------------------------------------------------------------------------

MACHINES = [("g1", "Ξηραντήριο"), ("g2", "Κοπτικό"), ("c1", "Пресс 1"), ("d1", "Größenprüfung"),
            ("t1", "Kırıcı"), ("t2", "İstif robotu"), ("l1", "Filler 1")]


@pytest.mark.parametrize("raw,want", [("ΞΗΡΑΝΤΗΡΙΟ", "g1"), ("Κοπτικό", "g2"), ("ΚΟΠΤΙΚΟ", "g2"),
                                      ("пресс 1", "c1"), ("GRÖSSENPRÜFUNG", "d1"), ("KIRICI", "t1"),
                                      ("istif robotu", "t2"), ("FILLER-01", "l1")])
def test_match_machines_in_any_script(raw, want):
    got = tm.match_machines([raw], MACHINES)[raw]
    assert got.machine_id == want and got.status == "auto" and got.score == 1.0
    assert got.machine == dict(MACHINES)[want]


def test_unknown_greek_name_is_not_guessed():
    got = tm.match_machines(["Φούρνος"], MACHINES)["Φούρνος"]
    assert got.machine_id is None and got.status in ("review", "none")


def test_accent_only_twins_are_not_guessed():
    ms = [("a", "Pressé"), ("b", "Préssé")]
    assert tm.match_machines(["Pressé"], ms)["Pressé"].machine_id == "a"
    assert tm.match_machines(["PRESSE"], ms)["PRESSE"].machine_id is None


def test_alias_still_wins():
    from parser.messy import normalise_machine_name

    got = tm.match_machines(["Filler one"], MACHINES, aliases={normalise_machine_name("Filler one"): "g1"})
    assert got["Filler one"].machine_id == "g1" and got["Filler one"].status == "alias"
