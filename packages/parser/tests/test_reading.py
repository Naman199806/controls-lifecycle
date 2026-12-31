"""Brief 394: one module reads numbers and dates, a column at a time. Synthetic sample cells."""
import json
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from parser import (decide_dates, decide_numbers, import_storeroom_csv, import_work_orders_csv, number_forms,
                    read_numeric_date)
from parser.mes import import_mes
from parser.process import import_process_csv

TABLE = json.loads((Path(__file__).parent / "fixtures" / "reading_examples.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", TABLE["numbers"], ids=lambda c: repr(c["text"]))
def test_number_examples(case):
    got = number_forms(case["text"])
    for key, mark in (("point", "."), ("comma", ",")):
        assert got.get(mark) == (None if case[key] is None else Decimal(case[key]))


@pytest.mark.parametrize("case", TABLE["columns"], ids=lambda c: repr(c["values"]))
def test_column_examples(case):
    r = decide_numbers(case["values"], choice=case.get("choice"), hint=case.get("hint"))
    assert (r.decimal, r.source, r.example) == (case["decimal"], case["source"], case["example"])


@pytest.mark.parametrize("case", TABLE["dates"], ids=lambda c: c["text"])
def test_date_examples(case):
    for order in ("month_first", "day_first"):
        try:
            got = read_numeric_date(case["text"], order)
        except ValueError:
            got = None
        assert (got.date().isoformat() if got else None) == case[order]


@pytest.mark.parametrize("case", TABLE["date_columns"], ids=lambda c: repr(c["values"]))
def test_date_column_examples(case):
    r = decide_dates(case["values"], choice=case.get("choice"))
    assert (r.order, r.source, r.example) == (case["order"], case["source"], case["example"])


# ---- property: writing a number in any style and reading its column gives the number back ------------

STYLES = [(group, decimal) for decimal, groups in ((".", ["", ",", " ", "'"]), (",", ["", ".", " ", "'"]))
          for group in groups]


def write(value: Decimal, group: str, decimal: str, negative: str) -> str:
    whole, _, frac = format(abs(value), "f").partition(".")
    text = f"{int(whole):,}".replace(",", group) + (decimal + frac if frac else "")
    if value >= 0:
        return text
    return {"lead": f"-{text}", "trail": f"{text}-", "paren": f"({text})"}[negative]


@given(st.lists(st.decimals(min_value=-10**9, max_value=10**9, places=2), min_size=1, max_size=20),
       st.sampled_from(STYLES), st.sampled_from(["lead", "trail", "paren"]))
def test_a_column_written_in_any_style_reads_back(values, style, negative):
    group, decimal = style
    cells = [write(v, group, decimal, negative) for v in values]
    reading = decide_numbers(cells)   # two places: a cell with a fraction can only be read one way
    assert [reading.read(c) for c in cells] == values


@given(st.integers(0, 10**9), st.sampled_from(STYLES))
def test_the_choice_always_reads_back_a_whole_number(value, style):
    group, decimal = style
    cell = write(Decimal(value), group, decimal, "lead")
    assert decide_numbers([cell], choice=decimal).read(cell) == value


# ---- every reader uses it ---------------------------------------------------------------------------

def test_spare_parts_read_the_column_and_say_so_when_it_reads_both_ways():
    r = import_storeroom_csv('Part,Qty,Cost\n1756-IF8,2,"1,250"\n1756-OF8,1,"40"\n')
    assert r.items[0].unit_cost == 1250
    [note] = r.readings
    assert (note.column, note.example, note.value, note.other) == ("Cost", "1,250", "1250", "1.25")
    r = import_storeroom_csv('Part,Qty,Cost\n1756-IF8,2,"1,250"\n1756-OF8,1,"40"\n', decimal=",")
    assert r.items[0].unit_cost == Decimal("1.25")


def test_spare_parts_one_clear_cell_settles_the_column_and_a_misfit_is_a_reason():
    r = import_storeroom_csv('Part,Qty,Cost\n1756-IF8,2,"1,250"\n1756-OF8,1,"12,50"\n1756-IB16,1,"1,250.00"\n'
                             '1756-OB16,1,"40,0"\n', decimal=",")
    assert [i.unit_cost for i in r.items] == [Decimal("1.25"), Decimal("12.5"), Decimal("40")]
    assert len(r.rejected) == 1 and "does not fit" in r.rejected[0].reason


def test_a_column_that_writes_both_ways_reads_the_clear_cells_and_says_so_for_the_rest():
    r = import_storeroom_csv('Part,Qty,Cost\n1756-IF8,2,"12,50"\n1756-OF8,1,"1.50"\n1756-IB16,1,"1,250"\n')
    assert [i.unit_cost for i in r.items[:2]] == [Decimal("12.5"), Decimal("1.5")]
    assert [n.example for n in r.readings] == ["1,250"]


WO = "id,opened,asset,hours\n"
MAP = {"external_id": "id", "opened_at": "opened", "asset_ref": "asset", "downtime_hours": "hours"}


def test_work_orders_whole_column_dates_and_decimals():
    r = import_work_orders_csv(WO + 'a,05/06/2026,M1,"1,5"\nb,13/06/2026,M1,2\n', format="generic", column_map=MAP)
    assert [(o.opened_at.month, o.downtime_minutes) for o in r.orders] == [(6, 90), (6, 120)]
    assert r.readings == []


def test_work_orders_ambiguous_date_is_said_and_switchable():
    text = WO + "a,05/06/2026,M1,1\n"
    r = import_work_orders_csv(text, format="generic", column_map=MAP)
    assert r.orders[0].opened_at.month == 5
    assert [(n.kind, n.value, n.other) for n in r.readings] == [("date", "2026-05-06", "2026-06-05")]
    r = import_work_orders_csv(text, format="generic", column_map=MAP, day_first=True)
    assert r.orders[0].opened_at.month == 6


def test_mes_decimal_comma_in_a_comma_file():
    r = import_mes('machine,start,duration_minutes\nM1,2026-01-05 08:00,"12,50"\n', kind="downtime")
    assert (r.events[0].end - r.events[0].start).total_seconds() == 750


def test_process_values():
    r = import_process_csv('timestamp,Temp\n2026-01-05 08:00,"12,50"\n2026-01-05 08:01,"1,250"\n'
                           '2026-01-05 08:02,abc\n')
    assert [s.value for s in r.parameters["Temp"].samples] == [12.5, 1.25]
    assert len(r.rejected) == 1
