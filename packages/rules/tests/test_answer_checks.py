"""Answer checks (brief 120) against synthetic programs, manuals and storerooms. No LLM, no network."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from rules import answer_checks as ac
from rules.answer_checks import CitationIn, ManualPageText, ProgramRung, Sources, StockLine, WeekCounts

PROGRAM = Path(__file__).resolve().parents[2] / "parser" / "tests" / "fixtures" / "trace_capper_faults.L5X"

RUNGS = [
    ProgramRung(program="MainProgram", routine="Faults", number=0, text="XIC(Jam_PE)TON(Jam_Tmr,2000,0);",
                comment="Jam photo-eye blocked"),
    ProgramRung(program="MainProgram", routine="Faults", number=1, text="XIC(Jam_Tmr.DN)OTL(Flt_Capper_Jam);"),
    ProgramRung(program="MainProgram", routine="Faults", number=2, text="XIC(Reset_PB)OTU(Flt_Capper_Jam);"),
    ProgramRung(program="MainProgram", routine="Hmi", number=0, text="Hmi_Jam := Flt_Capper_Jam;", kind="line"),
]
MANUAL = "doc-capper-1"
PAGES = [
    ManualPageText(document_id=MANUAL, page=1, text="SC-400 Capper. Operating manual."),
    ManualPageText(document_id=MANUAL, page=12, text="E21 Capper jam.\nCheck the infeed photo-\neye and clear the "
                                                     "starwheel. Reset with the RESET push-button."),
]
STOCK = [
    StockLine(catalog_number="1756-IB16", qty_on_hand=2, bin_location="A-03"),
    StockLine(catalog_number="1756-IB16", qty_on_hand=1, bin_location="B-11", storeroom="Spares 2"),
    StockLine(catalog_number="42EF-P2MPB-F4", qty_on_hand=0, bin_location="C-01"),
]
SRC = Sources(rungs=RUNGS, manual_pages=PAGES, manual_page_counts={MANUAL: 40},
              manual_titles={MANUAL: "SC-400 manual"}, stock=STOCK, work_orders=["WO-1001", "WO-1002"])


def rung(n, routine="Faults", program="MainProgram", quote=None):
    return CitationIn(id=f"{program}/{routine} rung {n}", kind="rung", program=program, routine=routine, number=n,
                      quote=quote)


# ---- rungs ----------------------------------------------------------------------------------------

def test_rung_that_exists_is_verified_and_opens_at_the_rung():
    r = ac.check_citation(rung(1), SRC)
    assert r.status == "verified" and r.rule == "RUNG-EXISTS-1"
    assert r.message == "MainProgram/Faults rung 1 is in the program on file."
    assert (r.open.program, r.open.routine, r.open.number) == ("MainProgram", "Faults", 1)
    assert r.source == ac.CHECKS_SOURCE


def test_rung_number_past_the_end_could_not_verify():
    r = ac.check_citation(rung(42), SRC)
    assert r.status == "not_verified"
    assert r.message == "Could not verify: MainProgram/Faults has no rung 42 (last is rung 2)."


def test_rung_in_a_routine_that_is_not_there_could_not_verify():
    r = ac.check_citation(rung(1, routine="Infeed"), SRC)
    assert r.status == "not_verified" and "routine MainProgram/Infeed is not in the program" in r.message


def test_rung_names_match_case_insensitively_and_quotes_are_checked():
    assert ac.check_citation(rung(0, routine="faults", program="mainprogram", quote="TON(Jam_Tmr"), SRC).status == "verified"
    assert ac.check_citation(rung(0, quote="jam photo eye blocked"), SRC).status == "verified"   # the comment counts
    bad = ac.check_citation(rung(0, quote="XIO(Guard_Closed)"), SRC)
    assert bad.status == "not_verified" and "does not contain the quoted logic" in bad.message


def test_st_line_and_routine_only_citations():
    assert ac.check_citation(rung(0, routine="Hmi"), SRC).message == "MainProgram/Hmi line 0 is in the program on file."
    r = ac.check_citation(CitationIn(id="plc:MainProgram/Faults", kind="rung", program="MainProgram", routine="Faults"), SRC)
    assert r.status == "verified" and "3 rungs" in r.message


def test_no_program_on_file_and_incomplete_citation():
    assert ac.check_citation(rung(1), Sources()).message == "Could not verify: no PLC program is on file for this machine."
    r = ac.check_citation(CitationIn(id="x", kind="rung", number=1), SRC)
    assert r.status == "not_verified" and "program and routine" in r.message


def test_against_a_real_parsed_program():
    from parser import build_logic_index
    ix = build_logic_index(PROGRAM)
    src = Sources(rungs=ix.rungs)
    assert ac.check_citation(rung(2, quote="OTU(Flt_Capper_Jam)"), src).status == "verified"
    assert ac.check_citation(rung(10), src).status == "not_verified"
    assert ac.check_citation(rung(9), src).status == "verified"


# ---- manual pages ---------------------------------------------------------------------------------

def page(n, quote=None, doc=MANUAL):
    return CitationIn(id=f"manual:{doc}:p{n}", kind="manual", label=f"SC-400 manual p.{n}", document_id=doc, page=n,
                      quote=quote)


def test_quote_on_the_page_is_verified_ignoring_case_spacing_and_hyphenation():
    r = ac.check_citation(page(12, "check the infeed photo-eye and clear the starwheel"), SRC)
    assert r.status == "verified" and r.message == "Page 12 of SC-400 manual contains the quoted text."
    assert (r.open.document_id, r.open.page) == (MANUAL, 12)
    assert ac.check_citation(page(12, "Check the infeed photoeye ... RESET push button"), SRC).status == "verified"


def test_quote_not_on_the_page_could_not_verify():
    r = ac.check_citation(page(12, "Replace the clutch plate"), SRC)
    assert r.status == "not_verified"
    assert r.message == "Could not verify: page 12 of SC-400 manual does not contain the quoted text."
    # parts out of order fail
    assert ac.check_citation(page(12, "RESET push-button ... infeed photo-eye"), SRC).status == "not_verified"


def test_page_beyond_the_manual_and_unknown_manual():
    assert ac.check_citation(page(77, "x"), SRC).message == "Could not verify: SC-400 manual has 40 pages; there is no page 77."
    assert ac.check_citation(page(30, "x"), SRC).message == "Could not verify: page 30 of SC-400 manual could not be read."
    assert "not on file" in ac.check_citation(page(1, "x", doc="other"), SRC).message
    assert "not on file" in ac.check_citation(page(1, "x"), Sources()).message


def test_page_without_a_quote_is_verified_as_existing():
    r = ac.check_citation(page(1), SRC)
    assert r.status == "verified" and "no text was quoted" in r.message
    assert ac.check_citation(page(12, "..."), SRC).status == "not_verified"


# ---- storeroom ------------------------------------------------------------------------------------

def part(cat, qty=None):
    return CitationIn(id=f"part:{cat}", kind="part", catalog_number=cat, qty=qty)


def test_part_in_the_storeroom_reports_quantity_and_bins_across_rows():
    r = ac.check_citation(part("1756-ib16"), SRC)
    assert r.status == "verified" and r.qty_on_hand == 3 and r.open.bins == ["A-03", "B-11"]
    assert r.message == "1756-IB16 is in the storeroom list: 3 on hand (bin A-03, B-11)."


def test_part_quantity_claim_must_match():
    assert ac.check_citation(part("1756-IB16", qty=3), SRC).status == "verified"
    r = ac.check_citation(part("1756-IB16", qty=5), SRC)
    assert r.status == "not_verified" and r.qty_on_hand == 3
    assert r.message == "Could not verify: the answer says 5 on hand; the storeroom list shows 3 (bin A-03, B-11)."


def test_part_not_listed_zero_on_hand_and_no_storeroom():
    assert ac.check_citation(part("1769-L33ER"), SRC).message == "Could not verify: 1769-L33ER is not in the storeroom list."
    zero = ac.check_citation(part("42EF-P2MPB-F4"), SRC)
    assert zero.status == "verified" and zero.qty_on_hand == 0 and "0 on hand" in zero.message
    assert "no storeroom list" in ac.check_citation(part("1756-IB16"), Sources()).message
    assert ac.check_citation(CitationIn(id="part:", kind="part"), SRC).status == "not_verified"


# ---- work orders and others -----------------------------------------------------------------------

def test_work_orders_and_machine_records():
    ok = ac.check_citation(CitationIn(id="wo:WO-1001", kind="work_order", work_order="wo-1001"), SRC)
    assert ok.status == "verified"
    assert ac.check_citation(CitationIn(id="wo:WO-9", kind="work_order", work_order="WO-9"), SRC).status == "not_verified"
    other = ac.check_citation(CitationIn(id="machine:1", kind="other", label="Machine record"), SRC)
    assert other.status == "not_checked" and other.rule == "NOT-CHECKABLE-1"


# ---- a whole answer -------------------------------------------------------------------------------

def test_answer_with_one_bad_citation_says_could_not_verify():
    res = ac.check_answer([rung(1), page(12, "clear the starwheel"), rung(42), part("1756-IB16")], SRC)
    assert (res.citation_count, res.verified_count, res.not_verified_count, res.all_verified) == (4, 3, 1, False)
    assert res.summary == "Could not verify: 1 of 4 cited sources did not check out."
    assert [r.status for r in res.results] == ["verified", "verified", "not_verified", "verified"]


def test_answer_all_verified_and_edge_cases():
    good = ac.check_answer([rung(1), CitationIn(id="machine:1", kind="other")], SRC)
    assert good.all_verified and good.summary == "All 1 cited sources checked against your files."
    assert ac.check_answer([], SRC).summary == "Could not verify: this answer cites no sources."
    only = ac.check_answer([CitationIn(id="machine:1", kind="other")], SRC)
    assert not only.all_verified and "none of the cited sources" in only.summary
    many = ac.check_answer([rung(1)] * (ac.MAX_CITATIONS + 2), SRC)
    assert many.citation_count == ac.MAX_CITATIONS + 2 and many.not_verified_count == 2


# ---- citation shapes from the features ------------------------------------------------------------

@pytest.mark.parametrize("raw,expect", [
    ({"id": "manual:d1:p12", "kind": "manual", "label": "M p.12", "document_id": "d1", "page": 12, "quote": "q"},
     ("manual", {"document_id": "d1", "page": 12, "quote": "q"})),
    ({"id": "manual:d1:p7", "kind": "manual", "label": "M p.7"}, ("manual", {"document_id": "d1", "page": 7})),
    ({"id": "fault:9", "kind": "fault_code", "label": "Fault table E21", "document_id": "d1", "page": 3},
     ("manual", {"document_id": "d1", "page": 3})),
    ({"id": "part:1756-IB16", "kind": "part", "label": "Part 1756-IB16"}, ("part", {"catalog_number": "1756-IB16"})),
    ({"id": "wo:WO-1", "kind": "work_order", "label": "Work order WO-1"}, ("work_order", {"work_order": "WO-1"})),
    ({"id": "plc:MainProgram/Faults", "kind": "plc", "label": "PLC routine MainProgram/Faults"},
     ("rung", {"program": "MainProgram", "routine": "Faults", "number": None})),
    ({"citation": "MainProgram/Faults rung 12"}, ("rung", {"program": "MainProgram", "routine": "Faults", "number": 12})),
    ({"id": "plc:P/R", "kind": "plc", "label": "PLC routine P/R rung 4"}, ("rung", {"number": 4})),
    ({"id": "machine:1", "kind": "machine", "label": "Machine record"}, ("other", {})),
])
def test_from_answer_citation(raw, expect):
    c = ac.from_answer_citation(raw)
    assert c.kind == expect[0]
    for k, v in expect[1].items():
        assert getattr(c, k) == v, k


def test_parse_rung_citation():
    assert ac.parse_rung_citation("MainProgram/Faults rung 12") == ("MainProgram", "Faults", 12)
    assert ac.parse_rung_citation("Main Program / Hmi line 3") == ("Main Program", "Hmi", 3)
    assert ac.parse_rung_citation("rung 12") is None


# ---- around the answer ----------------------------------------------------------------------------

def test_changes_machine_flags_instructions_that_touch_the_machine():
    assert ac.changes_machine("Replace the photo-eye 42EF-P2MPB-F4")
    assert ac.changes_machine("Reset the fault with the RESET push-button")
    assert ac.changes_machine("Power-cycle the drive")
    assert not ac.changes_machine("Fault E21 means the capper jammed.")
    assert not ac.changes_machine("Check whether the starwheel is blocked")


def test_fingerprints_ignore_case_and_spacing_but_not_content():
    assert ac.question_key("troubleshoot", "m1", "Why  E21?") == ac.question_key("troubleshoot", "m1", "why e21")
    assert ac.question_key("troubleshoot", "m1", "why e21") != ac.question_key("voice", "m1", "why e21")
    assert ac.question_key("troubleshoot", "m1", "why e21") != ac.question_key("troubleshoot", "m2", "why e21")
    h = ac.answer_hash("Clear the starwheel.", ["a", "b"])
    assert h == ac.answer_hash("clear the  starwheel", ["b", "a", "a"])
    assert h != ac.answer_hash("Clear the starwheel.", ["a"])
    assert h != ac.answer_hash("Replace the clutch.", ["a", "b"])


# ---- accuracy -------------------------------------------------------------------------------------

def wk(d, answers, verified, right, wrong, partly=0):
    return WeekCounts(period=date.fromisoformat(d), answers=answers, all_verified=verified,
                      rated=right + wrong + partly, right=right, wrong=wrong, partly=partly)


def test_accuracy_summary_shares_trend_and_pilot_evidence():
    s = ac.accuracy_summary([wk("2026-12-07", 10, 9, 6, 2), wk("2026-11-30", 8, 6, 3, 3, 1)])
    assert (s.answers, s.rated, s.right, s.wrong, s.partly, s.all_verified) == (18, 15, 9, 5, 1, 15)
    assert s.share_right == 0.6 and s.share_verified == pytest.approx(0.8333, abs=1e-4)
    assert [t.period.isoformat() for t in s.trend] == ["2026-11-30", "2026-12-07"]
    assert s.trend[1].share_right == 0.75 and s.direction == "up"
    assert s.pilot_evidence_value == 83.3
    assert s.headline == ("60% of rated answers marked right (9 of 15); "
                          "83% of answers had every citation verified (15 of 18).")


def test_accuracy_summary_empty_flat_and_down():
    e = ac.accuracy_summary([])
    assert e.share_right is None and e.direction == "not_enough_data" and e.pilot_evidence_value is None
    assert e.headline == "No cited answers on this line yet."
    assert ac.accuracy_summary([wk("2026-11-30", 4, 4, 3, 1), wk("2026-12-07", 4, 4, 3, 1)]).direction == "flat"
    assert ac.accuracy_summary([wk("2026-11-30", 4, 4, 4, 0), wk("2026-12-07", 4, 4, 2, 2)]).direction == "down"
    one = ac.accuracy_summary([wk("2026-12-07", 3, 1, 0, 0)])
    assert one.share_right is None and one.share_verified == pytest.approx(0.3333, abs=1e-4)


def test_week_start_is_monday():
    assert ac.week_start(date(2026, 12, 8)) == date(2026, 12, 7)
    assert ac.week_start(date(2026, 12, 13)) == date(2026, 12, 7)
    assert ac.week_start(date(2026, 12, 14)) == date(2026, 12, 14)


def test_short_quotes_match_whole_words_only():
    assert not ac.quote_on_page("reset", "Load the preset value.")
    assert ac.quote_on_page("preset", "Load the preset value.")
    assert ac.quote_on_page("infeed photo-eye", "the infeed photo-\neye")    # 15 letters: spacing ignored
    assert not ac.quote_on_page("photo-eye", "photo-\neye")                 # 8 letters: must match as words
