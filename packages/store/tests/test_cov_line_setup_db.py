"""Coverage for store.line_setup database functions: the wizard's steps, stations, machines, import, copy, finish."""
from __future__ import annotations

import uuid

import pytest

from store import line_setup as ls
from store import lines, machines, plants
from store.errors import StoreInvalidInput, StoreNotFound


def _tag():
    return uuid.uuid4().hex[:6]


@pytest.fixture
def env(a):
    with a() as s:
        p = plants.create(s, f"LS {_tag()}")
        st = ls.start_line(s, p.id, f"Line {_tag()}")
    return p, st


def test_start_basics_people_steps(a, b, env):
    p, st = env
    with a() as s:
        assert st.step == 1 and not st.stations and not st.finished_at
        out = ls.save_basics(s, st.line_id, {"products": ["Water", "water", " Juice "], "shift_pattern": "2x8",
                                             "ideal_rate_per_min": "120", "planned_stops": [{"name": "Break", "minutes_per_shift": 30}]},
                             name="Renamed", step=2)
        assert out.line_name == "Renamed" and out.step == 2 and out.basics["products"] == ["Water", "Juice"]
        assert ls.save_basics(s, st.line_id, {}, step=1).step == 2                  # never goes back
        out = ls.save_people(s, st.line_id, {"owner": {"name": "Ann", "user_id": str(uuid.uuid4())},
                                             "maintenance_lead": None}, step=4)
        assert out.people["owner"]["name"] == "Ann" and out.step == 4
        for bad, field in (({"shift_pattern": "7x1"}, "shift_pattern"), ({"ideal_rate_per_min": "fast"}, "ideal_rate_per_min"),
                           ({"ideal_rate_per_min": 0}, "ideal_rate_per_min"), ({"planned_stops": [{"name": "x", "minutes_per_shift": "z"}]}, "planned_stops"),
                           ({"planned_stops": [{"name": "x", "minutes_per_shift": 999}]}, "planned_stops"),
                           ({"planned_stops": [{"name": "x", "minutes_per_shift": 1}] * 21}, "planned_stops"),
                           ({"products": [f"p{i}" for i in range(21)]}, "products"),
                           ({"products": ["x" * 121]}, "products")):
            with pytest.raises(StoreInvalidInput) as e:
                ls.save_basics(s, st.line_id, bad)
            assert e.value.details["field"] == field
        assert ls.save_basics(s, st.line_id, {"ideal_rate_per_min": "", "shift_pattern": ""}).basics["ideal_rate_per_min"] is None
        for bad in ({"owner": {"name": ""}}, {"owner": {"name": "A", "user_id": "nope"}}):
            with pytest.raises(StoreInvalidInput):
                ls.save_people(s, st.line_id, bad)
        with pytest.raises(StoreInvalidInput):
            ls.save_basics(s, st.line_id, {}, step=9)
        with pytest.raises(StoreInvalidInput):
            ls.save_basics(s, st.line_id, {}, name="  ")
        with pytest.raises(StoreNotFound):
            ls.save_basics(s, uuid.uuid4(), {})
        with pytest.raises(StoreNotFound):
            ls.get_setup(s, uuid.uuid4())
        assert (st.line_id, "Renamed", 4) in ls.unfinished(s, p.id) and ls.unfinished(s)
    with b() as s:
        with pytest.raises(StoreNotFound):
            ls.get_setup(s, st.line_id)
        with pytest.raises(StoreNotFound):
            ls.save_people(s, st.line_id, {})
        assert ls.unfinished(s, p.id) == []


def test_stations_machines_finish(a, b, env):
    p, st = env
    lid = st.line_id
    with a() as s:
        with pytest.raises(StoreInvalidInput) as e:
            ls.finish(s, lid)
        assert e.value.details["missing"]
        out = ls.save_stations(s, lid, [ls.StationIn("Fill"), ls.StationIn(" Cap ", is_bottleneck=True, buffer_after=5),
                                        ls.StationIn("Label")], step=2)
        fill, cap, label = out.stations
        assert [x.name for x in out.stations] == ["Fill", "Cap", "Label"] and cap.is_bottleneck
        with pytest.raises(StoreNotFound):
            ls.add_machine(s, lid, ls.MachineIn("M", uuid.uuid4()))
        m1 = ls.add_machine(s, lid, ls.MachineIn("Filler 1", fill.id, vendor="Krones", model="Modulfill",
                                                 catalog_number="1756-L61", serial="S1", install_year=2014, criticality_class="A"))
        assert (m1.criticality_class, m1.station_id) == ("A", fill.id)
        m2 = ls.add_machine(s, lid, ls.MachineIn("Capper", cap.id, criticality_class="C"))
        for bad in ({"install_year": 1800}, {"criticality_class": "Z"}):
            with pytest.raises(StoreInvalidInput):
                ls.add_machine(s, lid, ls.MachineIn("Bad", fill.id, **bad))
        # an unassigned machine, as the plain machines module makes
        loose = machines.create(s, lid, "Loose")
        cur = ls.get_setup(s, lid)
        assert [x.name for x in cur.unassigned] == ["Loose"] and not [c for c in cur.checklist if c.key == "unassigned"][0].done
        moved = ls.update_machine(s, m2.id, name="Capper 2", vendor="Sidel", model="C1", category="packaging",
                                  station_id=label.id, serial="S2", install_year=2020, criticality_class="B")
        assert (moved.name, moved.station_id, moved.criticality_class) == ("Capper 2", label.id, "B")
        placed = ls.update_machine(s, loose.id, station_id=cap.id)
        assert placed.station_id == cap.id
        assert ls.update_machine(s, m1.id, serial=None).serial is None
        with pytest.raises(StoreNotFound):
            ls.update_machine(s, uuid.uuid4(), name="x")
        with pytest.raises(StoreNotFound):
            ls.update_machine(s, m1.id, station_id=uuid.uuid4())
        with pytest.raises(StoreInvalidInput):
            ls.update_machine(s, m1.id, criticality_class="Q")
        # stations: a busy station cannot be removed; unknown ids and duplicates are refused
        with pytest.raises(StoreInvalidInput):
            ls.save_stations(s, lid, [ls.StationIn("Cap", id=cap.id)])
        with pytest.raises(StoreNotFound):
            ls.save_stations(s, lid, [ls.StationIn("Ghost", id=uuid.uuid4())])
        with pytest.raises(StoreInvalidInput):
            ls.save_stations(s, lid, [ls.StationIn("A"), ls.StationIn("a")])
        with pytest.raises(StoreInvalidInput):
            ls.save_stations(s, lid, [ls.StationIn("A", id=fill.id), ls.StationIn("B", id=fill.id)])
        with pytest.raises(StoreInvalidInput):
            ls.save_stations(s, lid, [ls.StationIn("A", is_bottleneck=True), ls.StationIn("B", is_bottleneck=True)])
        with pytest.raises(StoreInvalidInput):
            ls.save_stations(s, lid, [ls.StationIn("A", buffer_after=-1)])
        with pytest.raises(StoreInvalidInput):
            ls.save_stations(s, lid, [ls.StationIn(f"S{i}") for i in range(ls.MAX_STATIONS + 1)])
        renamed = ls.save_stations(s, lid, [ls.StationIn("Label first", id=label.id), ls.StationIn("Fill", id=fill.id),
                                            ls.StationIn("Cap", id=cap.id, is_bottleneck=True)])
        assert [x.name for x in renamed.stations] == ["Label first", "Fill", "Cap"]
        done = ls.finish(s, lid)
        assert done.finished_at is not None and done.step == 5
        assert ls.finish(s, lid).finished_at == done.finished_at
        assert lid not in [u[0] for u in ls.unfinished(s)]
    with b() as s:
        with pytest.raises(StoreNotFound):
            ls.add_machine(s, lid, ls.MachineIn("M", fill.id))
        with pytest.raises(StoreNotFound):
            ls.update_machine(s, m1.id, name="hijack")
        with pytest.raises(StoreNotFound):
            ls.save_stations(s, lid, [])
        with pytest.raises(StoreNotFound):
            ls.finish(s, lid)


def test_import_rows_sample_and_copy(a, b, env):
    p, st = env
    lid = st.line_id
    with a() as s:
        done, added = ls.import_rows(s, lid, list(ls.SAMPLE_ROWS), sample=True)
        assert added == len(ls.SAMPLE_ROWS) and done.sample and done.basics["shift_pattern"] == "2x8"
        assert [x.name for x in done.stations][:2] == ["Depalletizer", "Filler"] and sum(x.is_bottleneck for x in done.stations) == 1
        assert ls.import_rows(s, lid, [{"station": "filler", "machine": "Filler 2"}])[1] == 1      # same station, any case
        for rows, msg in (([{"station": "", "machine": "x"}], "row 1"), ([{"station": "A", "machine": "x", "criticality_class": "Z"}], "row 1"),
                          ([{"station": "A", "machine": ""}], "row 1")):
            with pytest.raises(StoreInvalidInput) as e:
                ls.import_rows(s, lid, rows)
            assert msg in str(e.value) or e.value.details
        with pytest.raises(StoreInvalidInput):
            ls.import_rows(s, lid, [{"station": "S", "machine": "M"}] * (ls.MAX_MACHINES_PER_LINE + 1))
        with pytest.raises(StoreNotFound):
            ls.import_rows(s, uuid.uuid4(), [])
        copy = ls.copy_line(s, lid, p.id, " Copy ")
        assert copy.line_name == "Copy" and copy.line_id != lid
        assert [x.name for x in copy.stations] == [x.name for x in ls.get_setup(s, lid).stations]
        assert all(m.serial is None for x in copy.stations for m in x.machines)
        assert copy.basics == ls.get_setup(s, lid).basics and copy.step == 3
        with pytest.raises(StoreNotFound):
            ls.copy_line(s, uuid.uuid4(), p.id, "x")
        with pytest.raises(StoreInvalidInput):
            ls.copy_line(s, lid, p.id, " ")
    with b() as s:
        with pytest.raises(StoreNotFound):
            ls.copy_line(s, lid, p.id, "steal")
        with pytest.raises(StoreNotFound):
            ls.import_rows(s, lid, [])


def test_pure_helpers():
    assert ls.move_item(["a", "b", "c"], "a", 5) == ["b", "c", "a"] and ls.move_item(["a"], "z", 0) == ["a"]
    assert ls.class_to_criticality(None) is None and ls.class_to_criticality("A") == 5
    with pytest.raises(StoreInvalidInput):
        ls.class_to_criticality("Q")
