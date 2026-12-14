"""Line setup (brief 196): ordering, validation, checklist. Pure logic, no database."""
from __future__ import annotations

from uuid import uuid4

import pytest

from store.errors import StoreInvalidInput
from store.line_setup import (
    MachineRow, SAMPLE_ROWS, StationIn, StationRow, checklist, class_to_criticality, move_item, validate_basics,
    validate_people, validate_stations,
)


def test_move_item_reorders_and_clamps():
    assert move_item(["a", "b", "c"], "a", 2) == ["b", "c", "a"]
    assert move_item(["a", "b", "c"], "c", 0) == ["c", "a", "b"]
    assert move_item(["a", "b", "c"], "b", 99) == ["a", "c", "b"]
    assert move_item(["a", "b", "c"], "b", -5) == ["b", "a", "c"]
    assert move_item(["a", "b"], "zzz", 0) == ["a", "b"]


def test_criticality_class_maps_to_the_1_to_5_scale():
    assert [class_to_criticality(k) for k in ("A", "B", "C", None)] == [5, 3, 1, None]
    with pytest.raises(StoreInvalidInput):
        class_to_criticality("D")


def test_basics_are_cleaned_and_validated():
    got = validate_basics({"products": [" Water 500 ml ", "water 500 ML", "", "Juice"], "shift_pattern": "2x8",
                           "ideal_rate_per_min": "600",
                           "planned_stops": [{"name": " Breaks ", "minutes_per_shift": "30"}]})
    assert got == {"products": ["Water 500 ml", "Juice"], "shift_pattern": "2x8", "ideal_rate_per_min": 600.0,
                   "planned_stops": [{"name": "Breaks", "minutes_per_shift": 30.0}]}
    assert validate_basics({}) == {}                        # save as you go: nothing sent, nothing changed
    assert validate_basics({"ideal_rate_per_min": ""}) == {"ideal_rate_per_min": None}
    for bad in ({"ideal_rate_per_min": 0}, {"ideal_rate_per_min": "fast"}, {"shift_pattern": "weekends"},
                {"planned_stops": [{"name": "x", "minutes_per_shift": 600}]},
                {"planned_stops": [{"name": "", "minutes_per_shift": 5}]},
                {"products": [f"p{i}" for i in range(21)]}):
        with pytest.raises(StoreInvalidInput):
            validate_basics(bad)


def test_people_need_a_name_and_a_real_user_id():
    uid = str(uuid4())
    assert validate_people({"owner": {"name": " Olga  Owner ", "user_id": uid}, "maintenance_lead": None}) == {
        "owner": {"name": "Olga Owner", "user_id": uid}, "maintenance_lead": None}
    with pytest.raises(StoreInvalidInput):
        validate_people({"owner": {"name": "", "user_id": None}})
    with pytest.raises(StoreInvalidInput):
        validate_people({"owner": {"name": "A", "user_id": "nope"}})


def test_stations_keep_order_names_unique_one_bottleneck():
    a, b = uuid4(), uuid4()
    got = validate_stations([StationIn(" Filler ", a, True, 40), StationIn("Capper", b), StationIn("Labeler")])
    assert [(s.name, s.id, s.is_bottleneck, s.buffer_after) for s in got] == [
        ("Filler", a, True, 40), ("Capper", b, False, None), ("Labeler", None, False, None)]
    with pytest.raises(StoreInvalidInput):
        validate_stations([StationIn("Filler"), StationIn("filler")])
    with pytest.raises(StoreInvalidInput):
        validate_stations([StationIn("A", is_bottleneck=True), StationIn("B", is_bottleneck=True)])
    with pytest.raises(StoreInvalidInput):
        validate_stations([StationIn("A", buffer_after=-1)])
    with pytest.raises(StoreInvalidInput):
        validate_stations([StationIn("")])
    with pytest.raises(StoreInvalidInput):
        validate_stations([StationIn("A", a), StationIn("B", a)])


def _machine(name, **kw):
    return MachineRow(id=uuid4(), name=name, station_id=kw.pop("station_id", None), **kw)


def test_checklist_lists_what_is_set_and_missing_with_the_step_to_fix_it():
    empty = {c.key: c for c in checklist({}, {}, [], [])}
    assert not any(c.done for c in empty.values() if c.key not in ("unassigned",))
    assert {k for k, c in empty.items() if c.required} == {"stations", "machines"}
    assert empty["rate"].step == "basics" and empty["bottleneck"].step == "stations" and empty["owner"].step == "people"

    full_machine = _machine("Filler 1", vendor="Krones AG", model="Modulfill", criticality_class="A")
    st = StationRow(uuid4(), "Filler", 0, True, None, (full_machine,))
    lonely = StationRow(uuid4(), "Capper", 1)
    got = {c.key: c for c in checklist(
        {"products": ["Water"], "shift_pattern": "2x8", "ideal_rate_per_min": 600.0,
         "planned_stops": [{"name": "Breaks", "minutes_per_shift": 30.0}]},
        {"owner": {"name": "Olga"}}, [st, lonely], [_machine("Orphan")])}
    assert got["products"].done and got["shifts"].done and got["rate"].done and got["planned_stops"].done
    assert got["stations"].done and got["bottleneck"].done and got["machines"].done
    assert not got["empty_stations"].done and "Capper" in got["empty_stations"].detail
    assert not got["unassigned"].done and "Orphan" in got["unassigned"].detail
    assert got["machine_details"].done and got["owner"].done and not got["maintenance_lead"].done


def test_sample_rows_use_full_vendor_names_and_one_bottleneck():
    assert sum(1 for r in SAMPLE_ROWS if r.get("bottleneck")) == 1
    assert {r["vendor"] for r in SAMPLE_ROWS} <= {"Krones AG", "Sidel Group", "Rockwell Automation"}
    assert [r["station"] for r in SAMPLE_ROWS][0] == "Depalletizer"
