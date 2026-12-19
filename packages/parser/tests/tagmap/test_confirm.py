from datetime import datetime, timedelta, timezone

from parser.tagmap import TagRecord, confirm_machine, suggest_from_tags

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def series(values, step=30):
    return [(T0 + timedelta(seconds=step * i), v) for i, v in enumerate(values)]


def healthy():
    n = 21                                             # 10 minutes at 30 s
    run = [1 if (i // 4) % 2 == 0 else 0 for i in range(n)]       # runs 2 min, stops 2 min
    count, c = [], 0
    for i in range(n):
        if run[i]:
            c += 3
        count.append(c)
    cyc = [1 if run[i] and i % 2 == 0 else 0 for i in range(n)]
    return {"run_state": series(run), "good_count": series(count), "cycle_complete": series(cyc),
            "fault_code": series([0] * 10 + [21] * 5 + [0] * 6), "e_stop": series([1] * n)}


def test_toggling_run_bit_with_rising_count_is_confirmed():
    r = confirm_machine(healthy(), polarity={"e_stop": "true_means_ok"})
    assert {k: c.status for k, c in r.checks.items()} == {k: "confirmed" for k in healthy()}, r.checks
    assert r.status == "confirmed"
    assert r.checks["fault_code"].stats["codes"] == [0, 21]


def test_count_that_goes_down_is_flagged():
    s = healthy()
    s["good_count"] = series([5, 8, 11, 14, 17, 3, 6, 9, 12, 15, 18, 21, 24, 27, 30, 33, 36, 39, 42, 45, 48])
    r = confirm_machine(s)
    assert r.checks["good_count"].status == "flagged" and "go" in " ".join(r.checks["good_count"].reasons).lower()


def test_run_bit_stuck_on_is_flagged():
    s = healthy()
    s["run_state"] = series([1] * 21)
    r = confirm_machine(s)
    assert r.checks["run_state"].status == "flagged" and "always on" in r.checks["run_state"].reasons[0]


def test_count_rising_while_stopped_flags_both():
    s = healthy()
    s["run_state"] = series([0 if (i // 4) % 2 == 0 else 1 for i in range(21)])    # inverted
    r = confirm_machine(s)
    assert r.checks["run_state"].status == "flagged" and r.checks["good_count"].status == "flagged"
    assert r.status == "flagged"


def test_running_but_count_flat_flags_both():
    s = healthy()
    s["good_count"] = series([100] * 21)
    r = confirm_machine(s)
    assert r.checks["good_count"].status == "flagged" and r.checks["run_state"].status == "flagged"


def test_short_watch_is_insufficient_not_confirmed():
    s = {k: v[:6] for k, v in healthy().items()}
    r = confirm_machine(s)
    assert all(c.status == "insufficient" for c in r.checks.values()) and r.status == "insufficient"


def test_missing_values_are_no_data():
    r = confirm_machine({"run_state": [], "good_count": healthy()["good_count"]})
    assert r.checks["run_state"].status == "no_data" and r.status == "no_data"


def test_estop_active_while_running_is_flagged_with_polarity_hint():
    s = healthy()
    s["e_stop"] = series([0] * 21)                     # reads "not OK" the whole time yet the machine runs
    r = confirm_machine(s, polarity={"e_stop": "true_means_ok"})
    assert r.checks["e_stop"].status == "flagged" and "polarity" in r.checks["e_stop"].reasons[0]


def test_cycle_pulse_stuck_high_and_non_boolean_are_flagged():
    s = healthy()
    s["cycle_complete"] = series([1] * 21)
    assert confirm_machine(s).checks["cycle_complete"].status == "flagged"
    s["run_state"] = series([0, 5, 0, 7] * 5 + [0])
    assert confirm_machine(s).checks["run_state"].status == "flagged"


def test_string_and_bool_values_from_a_collector_are_understood():
    s = healthy()
    s["run_state"] = [(t, "true" if v else "false") for t, v in s["run_state"]]
    assert confirm_machine(s).checks["run_state"].status == "confirmed"


def test_cryptic_names_get_no_guess():
    recs = [TagRecord(a, a, "BOOL", None, "M1", a) for a in ("B3_0", "N7_3", "Tag1", "X17", "Bit_a")]
    s = suggest_from_tags(recs, source="x")
    assert not any(m.roles for m in s.machines)
