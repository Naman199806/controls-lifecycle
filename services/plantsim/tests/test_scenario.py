import pytest

from plantsim.scenario import ScenarioError, get_scenario, parse_scenario, scenario_names

REQUIRED = {"normal_shift", "network_drop", "flapping_link", "plc_restart", "tag_renamed", "tag_removed",
            "sparkplug_rebirth", "alarm_flood", "stuck_alarm", "out_of_order_duplicates", "clock_off_3_min", "dst_change",
            "bad_values", "unit_change", "sql_locked", "csv_half_written", "csv_dropped_twice", "api_down_2h",
            "collector_restart", "outbox_nearly_full"}


def test_every_scenario_in_the_brief_exists_and_parses():
    assert REQUIRED <= set(scenario_names())
    for n in scenario_names():
        sc = get_scenario(n)
        assert sc.name == n and sc.title and sc.description and sc.channels


def test_unknown_things_are_refused():
    base = {"name": "x", "title": "x"}
    with pytest.raises(ScenarioError, match="unknown type"):
        parse_scenario({**base, "faults": [{"type": "write_to_plc"}]})
    with pytest.raises(ScenarioError, match="unknown keys"):
        parse_scenario({**base, "faults": [{"type": "link_drop", "oops": 1}]})
    with pytest.raises(ScenarioError, match="inside the shift"):
        parse_scenario({**base, "hours": 1, "faults": [{"type": "link_drop", "at_min": 59, "minutes": 5}]})
    with pytest.raises(ScenarioError, match="channels"):
        parse_scenario({**base, "channels": ["modbus"]})
    with pytest.raises(ScenarioError, match="health"):
        parse_scenario({**base, "expect": {"health": "purple"}})


def test_gap_windows_follow_the_faults():
    sc = get_scenario("flapping_link")
    w = sc.windows(sc.spec().start, "flapping_link", channel="opcua")
    assert len(w) == 6 and all(b > a for a, b in w)
    assert get_scenario("normal_shift").windows(sc.spec().start, "link_drop") == []
