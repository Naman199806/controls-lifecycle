"""The draft layout rule (brief 343): order in, a not-to-scale drawing out. Synthetic machines only."""
from __future__ import annotations

from uuid import UUID

import pytest

from rules.draft_layout import (
    MAX_BESIDE, MAX_DRAFT_MACHINES, DraftInputError, DraftMachine, Entry, draft_layout, size_for, suggest_order,
    suggest_shape,
)
from rules.layout_checks import check_layout


def mid(n: int) -> UUID:
    return UUID(int=n)


def machines(n: int, name="Sample station {}", category="other") -> list[DraftMachine]:
    return [DraftMachine(mid(i), name.format(i), category) for i in range(1, n + 1)]


def in_order(ms) -> list[Entry]:
    return [Entry(m.id) for m in ms]


def issues(d):
    return check_layout(units="mm", width_mm=d.width_mm, depth_mm=d.depth_mm, items=d.items, links=d.links)


def of_kind(d, kind):
    return [i for i in d.items if i.kind == kind]


def centre(item):
    xs, ys = [p[0] for p in item.footprint], [p[1] for p in item.footprint]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


@pytest.mark.parametrize("count,rows", [(3, 1), (14, 3), (60, 6)])
def test_a_line_is_drawn_in_rows_that_turn_back(count, rows):
    ms = machines(count)
    d = draft_layout(in_order(ms), ms)
    assert issues(d) == []                                                    # publishable as it is
    placed = of_kind(d, "machine")
    assert [i.machine_id for i in placed] == [m.id for m in ms]
    ys = sorted({round(centre(i)[1]) for i in placed})
    assert len(ys) == rows
    first = [centre(i)[0] for i in placed if round(centre(i)[1]) == ys[0]]
    assert first == sorted(first)                                             # left to right
    if rows > 1:
        second = [centre(i)[0] for i in placed if round(centre(i)[1]) == ys[1]]
        assert second == sorted(second, reverse=True)                         # and back again
    # one product link and a conveyor between each pair of neighbours
    assert [(x.from_item, x.to_item) for x in d.links] == [(a.id, b.id) for a, b in zip(placed, placed[1:])]
    assert len(of_kind(d, "conveyor")) >= count - 1
    assert all(i.height_mm > 0 and i.label for i in d.items)
    assert "not to scale" in d.note.lower()


def test_side_by_side_and_a_side_branch():
    ms = machines(6)
    a, b, c, dd, e, f = (m.id for m in ms)
    d = draft_layout([Entry(a), Entry(b), Entry(c, "beside"), Entry(dd), Entry(e, "branch"), Entry(f, "branch")], ms)
    assert issues(d) == []
    item = {i.machine_id: i for i in of_kind(d, "machine")}
    assert centre(item[b])[0] == centre(item[c])[0] and centre(item[b])[1] < centre(item[c])[1]
    assert centre(item[e])[0] == centre(item[dd])[0] == centre(item[f])[0]
    assert centre(item[dd])[1] < centre(item[e])[1] < centre(item[f])[1]
    pairs = {(x.from_item, x.to_item) for x in d.links}
    ids = {k: v.id for k, v in item.items()}
    assert pairs == {(ids[x], ids[y]) for x, y in [(a, b), (a, c), (b, dd), (c, dd), (dd, e), (e, f)]}


def test_the_main_line_goes_on_past_a_branch():
    ms = machines(4)
    a, b, c, dd = (m.id for m in ms)
    d = draft_layout([Entry(a), Entry(b), Entry(c, "branch"), Entry(dd)], ms)
    item = {i.machine_id: i.id for i in of_kind(d, "machine")}
    assert {(x.from_item, x.to_item) for x in d.links} == {(item[a], item[b]), (item[b], item[c]), (item[b], item[dd])}


def test_machines_left_out_stay_off_the_drawing():
    ms = machines(3)
    d = draft_layout([Entry(ms[0].id), Entry(ms[2].id)], ms)
    assert [i.machine_id for i in of_kind(d, "machine")] == [ms[0].id, ms[2].id]


@pytest.mark.parametrize("entries,words", [
    ([], "at least one"),
    ([Entry(mid(1), "beside")], "first"),
    ([Entry(mid(1), "branch")], "first"),
    ([Entry(mid(1)), Entry(mid(1))], "twice"),
    ([Entry(mid(99))], "not on this line"),
    ([Entry(mid(1)), Entry(mid(2), "over")], "place"),
    ([Entry(mid(1)), Entry(mid(2), "branch"), Entry(mid(3), "beside")], "branch"),
])
def test_a_broken_order_is_refused_in_words(entries, words):
    with pytest.raises(DraftInputError, match=words):
        draft_layout(entries, machines(3))


def test_limits():
    ms = machines(MAX_BESIDE + 3)
    with pytest.raises(DraftInputError, match="side by side"):
        draft_layout([Entry(ms[0].id)] + [Entry(m.id, "beside") for m in ms[1:]], ms)
    many = machines(MAX_DRAFT_MACHINES + 1)
    with pytest.raises(DraftInputError, match="at most"):
        draft_layout(in_order(many), many)


def test_the_largest_draft_is_still_a_drawing_the_store_takes():
    ms = machines(MAX_DRAFT_MACHINES)
    d = draft_layout(in_order(ms), ms)
    assert issues(d) == []


def test_every_size_says_where_it_came_from():
    by_name = size_for(DraftMachine(mid(1), "Sample filler", "other"))
    by_type = size_for(DraftMachine(mid(1), "M-3", "robot_cell"))
    chosen = size_for(DraftMachine(mid(1), "Sample filler", "other", chosen_shape="oven"))
    unknown = size_for(DraftMachine(mid(1), "M-4", "other"))
    assert (by_name.shape, by_type.shape, chosen.shape, unknown.shape) == ("filler", "robot", "oven", "block")
    assert "from its name" in by_name.source and "from its equipment type" in by_type.source
    assert "chosen on the machine" in chosen.source and "not known" in unknown.source
    assert all("not measured" in s.source for s in (by_name, by_type, chosen, unknown))
    assert all(min(s.width_mm, s.depth_mm, s.height_mm) >= 500 for s in (by_name, by_type, chosen, unknown))


def test_shape_words_match_the_3d_rule():
    for name, shape in [("Depalletizer", "palletizer"), ("Label check", "gate"), ("Filler PLC cell", "filler"),
                        ("Air compressor", None), ("Recapture unit", None)]:
        assert suggest_shape(name, None) == shape, name


def names(*all_):
    return [DraftMachine(mid(i), n, "other") for i, n in enumerate(all_, 1)]


def order_of(s, ms):
    by_id = {m.id: m.name for m in ms}
    return [by_id[e.machine_id] for e in s.entries]


def test_order_from_stations_first():
    ms = names("B", "A", "C")
    s = suggest_order(ms, stations=[mid(3), mid(1)], links=[(mid(2), mid(1), "product")])
    assert s.basis == "stations" and order_of(s, ms) == ["C", "B", "A"]        # A is on no station: it goes last
    assert "station" in s.why


def test_order_from_existing_links_with_side_by_side_and_scrap():
    ms = names("Out", "In", "Left", "Right", "Reject")
    out, in_, left, right, reject = (m.id for m in ms)
    links = [(in_, left, "product"), (in_, right, "product"), (left, out, "product"), (right, out, "product"),
             (left, reject, "scrap")]
    s = suggest_order(ms, links=links)
    assert s.basis == "links"
    assert order_of(s, ms) == ["In", "Left", "Right", "Reject", "Out"] or order_of(s, ms) == ["In", "Left", "Right", "Out", "Reject"]
    places = {e.machine_id: e.place for e in s.entries}
    assert places[right] == "beside" and places[reject] == "branch"
    draft_layout(s.entries, ms)                                               # what is suggested can be drawn


def test_order_from_numbers_in_the_names():
    ms = names("Station 10", "Station 2", "Station 1", "Spare bench")
    s = suggest_order(ms)
    assert s.basis == "numbers" and order_of(s, ms) == ["Station 1", "Station 2", "Station 10", "Spare bench"]


def test_order_from_what_the_machines_are_called():
    ms = names("Palletizer", "Capper", "Filler 2", "Depalletizer", "Filler 1", "Labeller")
    s = suggest_order(ms)
    assert s.basis == "names"
    assert order_of(s, ms) == ["Depalletizer", "Filler 1", "Filler 2", "Capper", "Labeller", "Palletizer"]
    assert [e.place for e in s.entries] == ["next", "next", "beside", "next", "next", "next"]


def test_nothing_to_go_on_is_said():
    ms = names("Zeta", "Alpha")
    s = suggest_order(ms)
    assert s.basis == "list" and order_of(s, ms) == ["Zeta", "Alpha"] and "drag" in s.why.lower()


def belts(d):
    return of_kind(d, "conveyor")


def test_a_row_turns_straight_down_and_goes_round_a_side_branch():
    ms = machines(5)
    straight = draft_layout(in_order(ms[:4]), ms)                       # three to a row: the fourth starts row two
    assert [b.rotation_deg for b in belts(straight)] == [0, 0, 90]
    entries = [Entry(ms[0].id), Entry(ms[1].id), Entry(ms[2].id), Entry(ms[4].id, "branch"), Entry(ms[3].id)]
    around = draft_layout(entries, ms)
    assert issues(around) == []
    assert [b.rotation_deg for b in belts(around)] == [0, 0, 90, 0]   # the branch, then one belt out, down and back
    assert len(belts(around)[-1].footprint) == 8


def test_every_drafted_conveyor_is_the_belt_of_a_link():
    ms = machines(14)
    d = draft_layout(in_order(ms), ms)
    assert sorted(x.belt.item_id.int for x in d.links) == sorted(b.id.int for b in belts(d))
    ms = machines(6)
    a, b, c, dd, e, f = (m.id for m in ms)
    d = draft_layout([Entry(a), Entry(b), Entry(c, "beside"), Entry(dd), Entry(e, "branch"), Entry(f, "branch")], ms)
    attached = [x.belt.item_id for x in d.links if x.belt]
    assert sorted(i.int for i in attached) == sorted(c.id.int for c in belts(d))
    for x in d.links:
        if x.belt:
            assert x.belt.width_mm == 500 and len(x.path) >= 2


def test_an_accumulation_table_stands_before_the_case_packer():
    ms = names("Case packer", "Accumulation table", "Labeller")
    assert order_of(suggest_order(ms), ms) == ["Labeller", "Accumulation table", "Case packer"]
