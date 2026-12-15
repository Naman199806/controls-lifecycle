"""Loss tree and fault-map rules without a database (brief 213): roll-up, re-roll-up diff, validation, CSV, unmapped faults."""
import pytest

from store import loss_tree_rules as R
from store.errors import StoreInvalidInput


def tree():
    return R.sample_tree()


def by_name(nodes, name):
    return next(n for n in nodes if n["name"] == name)


def test_sample_tree_is_valid_three_levels_and_covers_every_big_loss():
    nodes = R.validate_tree(tree())
    assert max(R.depth_of(n["id"], {x["id"]: x for x in nodes}) for n in nodes) == 3
    assert set(R.roll_up(nodes).values()) == set(R.BIG_KEYS)
    leaf = by_name(nodes, "Jam at infeed")
    assert R.roll_up(nodes)[leaf["id"]] == "minor_stops"


def test_every_leaf_needs_a_big_loss_and_a_parent_has_none():
    nodes = tree()
    by_name(nodes, "Jam at infeed")["big_loss"] = None
    with pytest.raises(StoreInvalidInput) as e:
        R.validate_tree(nodes)
    assert e.value.details["loss_code"] == R.TREE_INVALID
    nodes = tree()
    by_name(nodes, "Infeed")["big_loss"] = "minor_stops"
    with pytest.raises(StoreInvalidInput):
        R.validate_tree(nodes)


def test_no_orphans_no_fourth_level_no_duplicate_siblings():
    nodes = tree()
    by_name(nodes, "Jam at infeed")["parent_id"] = "ghost"
    with pytest.raises(StoreInvalidInput) as e:
        R.validate_tree(nodes)
    assert e.value.details["loss_code"] == R.ORPHAN
    nodes = tree()
    leaf = by_name(nodes, "Jam at infeed")
    nodes.append({"id": "deep", "parent_id": leaf["id"], "name": "Fourth", "big_loss": "minor_stops", "retired_into": None})
    leaf["big_loss"] = None
    with pytest.raises(StoreInvalidInput):
        R.validate_tree(nodes)
    nodes = tree()
    nodes.append({"id": "dup", "parent_id": by_name(nodes, "Infeed")["id"], "name": " jam AT infeed", "big_loss": "minor_stops", "retired_into": None})
    with pytest.raises(StoreInvalidInput):
        R.validate_tree(nodes)


def test_unknown_big_loss_and_cycles_are_refused():
    nodes = [{"id": "a", "parent_id": "b", "name": "A", "big_loss": None}, {"id": "b", "parent_id": "a", "name": "B", "big_loss": None}]
    with pytest.raises(StoreInvalidInput):
        R.validate_tree(nodes)
    with pytest.raises(StoreInvalidInput):
        R.validate_tree([{"id": "a", "parent_id": None, "name": "A", "big_loss": "dust"}])


def test_rename_keeps_the_id_so_history_keeps_its_reason():
    old = R.validate_tree(tree())
    new = [dict(n) for n in old]
    leaf = by_name(new, "Jam at infeed")
    leaf["name"] = "Infeed jam"
    R.validate_tree(new, previous=old)
    stops = [R.Stop(10, reason=leaf["id"])]
    assert R.minutes_by_loss(stops, old, [])["minor_stops"] == 10
    assert R.minutes_by_loss(stops, new, [])["minor_stops"] == 10


def test_dropping_a_reason_is_refused_retiring_maps_history_to_another():
    old = R.validate_tree(tree())
    jam, blocked = by_name(old, "Jam at infeed"), by_name(old, "Blocked sensor")
    without = [n for n in old if n["id"] != jam["id"]]
    with pytest.raises(StoreInvalidInput) as e:
        R.validate_tree(without, previous=old)
    assert e.value.details["loss_code"] == R.ORPHAN
    new = [dict(n) for n in old]
    by_name(new, "Jam at infeed")["retired_into"] = blocked["id"]
    by_name(new, "Jam at infeed")["big_loss"] = "minor_stops"
    R.validate_tree(new, previous=old)
    assert R.roll_up(new)[jam["id"]] == "minor_stops"
    assert jam["id"] not in {n["id"] for n in R.active_leaves(new)}
    # a retired reason cannot point at a retired reason, itself, or a parent
    bad = [dict(n) for n in new]
    by_name(bad, "Blocked sensor")["retired_into"] = jam["id"]
    with pytest.raises(StoreInvalidInput):
        R.validate_tree(bad)


def test_retiring_into_another_big_loss_moves_history_and_the_diff_shows_it():
    old = R.validate_tree(tree())
    jam, setup = by_name(old, "Jam at infeed"), by_name(old, "Format change")
    new = [dict(n) for n in old]
    by_name(new, "Jam at infeed")["retired_into"] = setup["id"]
    stops = [R.Stop(30, reason=jam["id"]), R.Stop(5, reason=setup["id"]), R.Stop(12), R.Stop(8, planned=True)]
    d = R.reroll_diff(stops, old_nodes=old, new_nodes=new, old_entries=[], new_entries=[])
    row = {r["loss"]: r for r in d["rows"]}
    assert (row["minor_stops"]["before"], row["minor_stops"]["after"]) == (30, 0)
    assert (row["setup_changeover"]["before"], row["setup_changeover"]["after"]) == (5, 35)
    assert row["unclassified"]["before"] == row["unclassified"]["after"] == 12
    assert row["planned_stop"]["after"] == 8
    assert d["stops_moved"] == 1 and d["minutes_moved"] == 30
    assert d["availability_loss_before"] == d["availability_loss_after"] == 35


def test_changing_a_leaf_to_planned_leaves_availability():
    old = R.validate_tree(tree())
    new = [dict(n) for n in old]
    by_name(new, "Cleaning")["big_loss"] = R.PLANNED
    d = R.reroll_diff([R.Stop(20, reason=by_name(old, "Cleaning")["id"])], old_nodes=old, new_nodes=new, old_entries=[], new_entries=[])
    assert d["availability_loss_before"] == 20 and d["availability_loss_after"] == 0 and d["excluded_after"] == 20


def test_fault_map_machine_beats_model_and_codes_fold_case_and_zeros():
    nodes = R.validate_tree(tree())
    jam, blk = by_name(nodes, "Jam at infeed")["id"], by_name(nodes, "Valve or seal failure")["id"]
    ids = {n["id"] for n in R.active_leaves(nodes)}
    entries = [R.validate_map_entry("F021", jam, model="Filler X1", active_ids=ids),
               R.validate_map_entry("f21", blk, machine_id="m1", active_ids=ids)]
    assert entries[0]["code_key"] == entries[1]["code_key"] == "f21"
    assert R.resolve_fault("F21", machine_id="m1", model="filler x1", entries=entries)["reason_id"] == blk
    assert R.resolve_fault("F21", machine_id="m2", model="Filler  X1", entries=entries)["reason_id"] == jam
    assert R.resolve_fault("F22", machine_id="m1", model=None, entries=entries) is None
    assert R.resolve_fault("F21", machine_id="m2", model="Other", entries=entries) is None


def test_fault_map_entry_validation():
    ids = {"a"}
    with pytest.raises(StoreInvalidInput):
        R.validate_map_entry("", "a", model="M", active_ids=ids)
    with pytest.raises(StoreInvalidInput):
        R.validate_map_entry("F1", "a", active_ids=ids)                       # neither machine nor model
    with pytest.raises(StoreInvalidInput):
        R.validate_map_entry("F1", "a", machine_id="m", model="M", active_ids=ids)
    with pytest.raises(StoreInvalidInput) as e:
        R.validate_map_entry("F1", "ghost", model="M", active_ids=ids)       # orphan reason
    assert e.value.details["loss_code"] == R.ORPHAN


def test_classify_order_reason_then_fault_then_planned_then_unclassified():
    nodes = R.validate_tree(tree())
    jam, fmt = by_name(nodes, "Jam at infeed")["id"], by_name(nodes, "Format change")["id"]
    entries = [R.validate_map_entry("F21", jam, model="M")]
    assert R.classify(R.Stop(1, reason=fmt, fault="F21", model="M"), nodes, entries) == "setup_changeover"
    assert R.classify(R.Stop(1, fault="F21", model="M"), nodes, entries) == "minor_stops"
    assert R.classify(R.Stop(1, reason="Setup > Changeover > Format change"), nodes, entries) == "setup_changeover"
    assert R.classify(R.Stop(1, planned=True), nodes, entries) == R.PLANNED
    assert R.classify(R.Stop(1, fault="F99", model="M"), nodes, entries) == R.UNCLASSIFIED


def test_unmapped_faults_list_biggest_minutes_first_and_skip_mapped_and_planned():
    nodes = R.validate_tree(tree())
    entries = [R.validate_map_entry("F21", by_name(nodes, "Jam at infeed")["id"], machine_id="m1")]
    stops = [R.Stop(5, fault="F30", machine_id="m1"), R.Stop(50, fault="F31", machine_id="m1"), R.Stop(7, fault="f030", machine_id="m1"),
             R.Stop(99, fault="F21", machine_id="m1"), R.Stop(40, fault="F40", machine_id="m1", planned=True), R.Stop(9, machine_id="m1")]
    got = R.unmapped_faults(stops, nodes, entries)
    assert [(g["code_key"], g["minutes"], g["stops"]) for g in got] == [("f31", 50.0, 1), ("f30", 12.0, 2)]
    assert got[-1]["cumulative_share"] == 1.0


def test_tree_csv_levels_and_path_forms():
    nodes = R.parse_tree_csv("Level 1,Level 2,Level 3,Big loss\nBreakdown,Filler,Jam at infeed,Breakdowns\n"
                             "Breakdown,Filler,Seal,breakdowns\nPlanned,Break,,planned stop\n")
    assert len(nodes) == 6 and R.roll_up(nodes)[by_name(nodes, "Break")["id"]] == R.PLANNED
    nodes = R.parse_tree_csv("path;big_loss\nMinor stop > Infeed > Jam;minor_stops\nMinor stop > Infeed > Gap;minor_stops\n")
    assert len(nodes) == 4


def test_tree_csv_errors_are_readable():
    with pytest.raises(StoreInvalidInput):
        R.parse_tree_csv("level 1,big loss\nA,sparkles\n")
    with pytest.raises(StoreInvalidInput):
        R.parse_tree_csv("level 1\nA\n")
    with pytest.raises(StoreInvalidInput):
        R.parse_tree_csv("only a header\n")
    with pytest.raises(StoreInvalidInput):
        R.parse_tree_csv("path,big loss\nA > B > C > D,breakdowns\n")


def test_map_csv_and_path_lookup():
    rows = R.parse_map_csv("code,reason,model\nF21,Minor stop > Infeed > Jam at infeed,Filler X1\n,,\nF22,Jam at infeed,Filler X1\n")
    assert [r["row"] for r in rows] == [2, 4]
    nodes = R.validate_tree(tree())
    assert R.find_by_path(rows[0]["reason"], nodes)["name"] == "Jam at infeed"
    assert R.find_by_path("Jam at infeed", nodes)["name"] == "Jam at infeed"
    assert R.find_by_path("Nonsense", nodes) is None
    with pytest.raises(StoreInvalidInput):
        R.parse_map_csv("a,b\n1,2\n")


def test_reason_view_for_pickers_lists_active_leaves_only():
    nodes = R.validate_tree(tree())
    nodes = [dict(n) for n in nodes]
    by_name(nodes, "Jam at infeed")["retired_into"] = by_name(nodes, "Blocked sensor")["id"]
    labels = [r["label"] for r in R.reason_view(nodes)]
    assert "Minor stop › Infeed › Blocked sensor" in labels and not any("Jam at infeed" in x for x in labels)
    assert next(r for r in R.reason_view(nodes) if r["big_loss"] == R.PLANNED)["excluded_from_availability"] is True
