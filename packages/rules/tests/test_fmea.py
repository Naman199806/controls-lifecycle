"""rules.fmea (brief 106): PFMEA / DFMEA / equipment FMEA rows, AIAG-VDA action priority, RPN, completeness checks,
and the XLSX layouts (import header mapping, export table)."""
from __future__ import annotations

import pytest

from rules import fmea


def row(**kw):
    base = dict(item="Station 20 press-fit", function="Press bearing to depth", failure_mode="Bearing not seated",
                effect="Noise at end of line", severity=7, cause="Worn press tool", prevention_control="PM on tool",
                occurrence=4, detection_control="Force-distance monitor", detection=3)
    base.update(kw)
    return fmea.FmeaRow(**base)


@pytest.mark.parametrize("s,o,d,ap", [
    (10, 10, 10, "H"), (9, 2, 5, "M"), (9, 2, 1, "L"), (9, 1, 10, "L"), (8, 8, 1, "H"), (8, 6, 5, "H"), (8, 4, 7, "H"),
    (8, 4, 4, "M"), (8, 2, 7, "M"), (7, 2, 4, "L"), (5, 8, 5, "H"), (5, 6, 7, "M"), (5, 4, 7, "M"), (5, 4, 6, "L"),
    (3, 8, 7, "M"), (3, 8, 4, "L"), (1, 10, 10, "L"),
])
def test_action_priority_follows_the_aiag_vda_table(s, o, d, ap):
    assert fmea.action_priority(s, o, d) == ap


def test_score_and_rpn():
    sc = fmea.score_row(row())
    assert (sc.rpn, sc.action_priority, sc.complete) == (84, "M", True)
    assert fmea.score_row(row(detection=None)) == fmea.RowScore(rpn=None, action_priority=None, complete=False)
    with pytest.raises(ValueError):
        row(severity=11)


def test_completeness_checks():
    assert fmea.check_row(row(), "pfmea").ok
    bad = fmea.check_row(row(failure_mode="", occurrence=None), "pfmea")
    assert {i.field for i in bad.issues} == {"failure_mode", "occurrence"}
    high = row(severity=9, occurrence=6, detection=7)
    res = fmea.check_row(high, "pfmea")
    assert not res.ok and res.issues[0].code == "high_priority_without_action"
    assert fmea.check_row(high.model_copy(update={"actions": "Add vision check", "owner": "J. Park",
                                                   "due": "2027-01-15"}), "pfmea").ok
    no_owner = fmea.check_row(high.model_copy(update={"actions": "Add vision check"}), "pfmea")
    assert [i.code for i in no_owner.issues if i.blocking] == ["action_without_owner", "action_without_due"]
    assert fmea.check_row(high.model_copy(update={"justification": "Accepted by customer"}), "dfmea").ok
    # a safety severity needs a person's note on why the rating holds
    assert any(i.code == "safety_severity" and not i.blocking for i in fmea.check_row(row(severity=10), "efmea").issues)


def test_document_check_and_summary():
    rows = [row(), row(severity=9, occurrence=6, detection=7), row(cause="")]
    doc = fmea.check_document(rows, "pfmea")
    assert not doc.ok and doc.counts == {"H": 1, "M": 1, "L": 0, "incomplete": 1, "rows": 3}
    assert {i.row for i in doc.issues} == {1, 2}
    assert not fmea.check_document([], "pfmea").ok


def test_item_label_by_type():
    assert fmea.ITEM_LABEL["pfmea"] == "Process step"
    assert fmea.ITEM_LABEL["dfmea"] == "Item / component"
    assert fmea.ITEM_LABEL["efmea"] == "Machine / subsystem"


AIAG_VDA = [
    ["Process FMEA", None, None],
    ["Company: synthetic", None, None],
    ["Process Item", "Process Step", "Function of the Process Step", "Failure Effects (FE)", "Severity (S) of FE",
     "Failure Mode (FM)", "Failure Cause (FC)", "Current Prevention Control (PC) of FC", "Occurrence (O) of FC",
     "Current Detection Controls (DC) of FC or FM", "Detection (D) of FC/FM", "PFMEA AP", "Prevention Action",
     "Responsible Person's Name", "Target Completion Date"],
    ["Line 4", "OP20 press-fit", "Press bearing", "Noise", 7, "Not seated", "Worn tool", "PM", 4, "Force monitor", 3,
     "L", "", "", ""],
    ["Line 4", "OP30 torque", "Torque bolts", "Loose joint", "9", "Under-torque", "Tool drift", "Calibration", "6",
     "Visual", "7", "H", "Add DC nutrunner", "A. Rao", "2027-02-01"],
    [None, None, None, None, None, None, None, None, None, None, None, None, None, None, None],
]

AIAG_4TH = [
    ["Item / Function", "Potential Failure Mode", "Potential Effect(s) of Failure", "Sev",
     "Potential Cause(s) of Failure", "Current Design Controls Prevention", "Occ", "Current Design Controls Detection",
     "Det", "R.P.N.", "Recommended Action(s)", "Responsibility & Target Completion Date"],
    ["Housing", "Crack", "Leak", 8, "Thin wall", "Design rule", 3, "Pressure test", 4, 96, "", ""],
]


def test_import_maps_the_aiag_vda_layout():
    got = fmea.rows_from_table(AIAG_VDA, "pfmea")
    assert got.header_row == 3 and got.skipped == 1 and len(got.rows) == 2
    r = got.rows[1]
    assert (r.item, r.failure_mode, r.effect, r.cause) == ("OP30 torque", "Under-torque", "Loose joint", "Tool drift")
    assert (r.severity, r.occurrence, r.detection) == (9, 6, 7)
    assert (r.actions, r.owner, r.due) == ("Add DC nutrunner", "A. Rao", "2027-02-01")
    assert got.mapped["item"] == "Process Step" and got.mapped["severity"] == "Severity (S) of FE"


def test_import_maps_the_aiag_4th_layout_and_reports_bad_ratings():
    table = AIAG_4TH + [["Cover", "Warp", "Gap", 15, "Heat", "", 2, "", 5, None, "", ""]]
    got = fmea.rows_from_table(table, "dfmea")
    assert got.header_row == 1 and len(got.rows) == 2
    assert got.rows[0].item == "Housing" and got.rows[0].severity == 8 and got.rows[0].detection == 4
    assert got.rows[1].severity is None
    assert got.warnings and "row 3" in got.warnings[0] and "severity" in got.warnings[0]


def test_import_refuses_a_sheet_without_an_fmea_header():
    with pytest.raises(fmea.FmeaInputError):
        fmea.rows_from_table([["Name", "Qty"], ["Bolt", 4]], "pfmea")


def test_export_round_trips_through_import():
    rows = [row(), row(severity=9, occurrence=6, detection=7, actions="Add nutrunner", owner="A. Rao",
                       due="2027-02-01")]
    table = fmea.xlsx_table(rows, "pfmea")
    assert table[0][0] == "Process step" and "AP" in table[0] and "RPN" in table[0]
    assert table[2][table[0].index("AP")] == "H"
    back = fmea.rows_from_table(table, "pfmea")
    assert back.rows == rows
