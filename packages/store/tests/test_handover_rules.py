"""Handover selection rules (brief 289). Pure, no database: what goes in, in what order, and why."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from store import handover as h

T0 = datetime(2026, 12, 1, 14, 0, tzinfo=timezone.utc)


def c(kind, text, sid, minutes=None, at=0, src=None):
    return h.Candidate(kind, text, src or {"loss": "stop", "down": "incident", "safety": "alarm",
                                           "work_order": "work_order", "fix": "incident"}[kind], sid,
                       f"/x/{sid}", minutes, T0 + timedelta(minutes=at))


def test_top_three_losses_by_minutes_grouped_by_reason():
    stops = [c("loss", "Jam", "s1", 10), c("loss", "Jam", "s2", 15), c("loss", "Changeover", "s3", 30),
             c("loss", "Sensor", "s4", 5), c("loss", "Starved", "s5", 8), c("loss", "Label", "s6", 1)]
    items = h.select_items(h.Facts(stops=stops))
    assert [i.text for i in items] == ["Changeover: 30 min in 1 stop", "Jam: 25 min in 2 stops", "Starved: 8 min in 1 stop"]
    assert [i.rank for i in items] == [1, 2, 3] and all(i.kind == "loss" for i in items)


def test_loss_ties_are_stable_by_name():
    stops = [c("loss", "B", "s1", 10), c("loss", "A", "s2", 10)]
    assert [i.text.split(":")[0] for i in h.select_items(h.Facts(stops=stops))] == ["A", "B"]


def test_order_is_down_then_safety_then_losses_then_work_orders_then_fixes():
    f = h.Facts(stops=[c("loss", "Jam", "s1", 12)], still_down=[c("down", "Still open: Filler", "i1")],
                safety_alarms=[c("safety", "Filler: E-stop pressed", "a1")],
                work_orders=[c("work_order", "Open work order", "w1")], fixes=[c("fix", "Fixed jam", "i2")])
    assert [i.kind for i in h.select_items(f)] == ["down", "safety", "loss", "work_order", "fix"]
    assert [i.safety for i in h.select_items(f)] == [False, True, False, False, False]


def test_caps_and_no_duplicate_source():
    f = h.Facts(safety_alarms=[c("safety", f"Guard {n}", f"a{n}", at=n) for n in range(9)],
                work_orders=[c("work_order", f"WO {n}", f"w{n}", at=n) for n in range(6)],
                fixes=[c("fix", "Fixed", "i1"), c("fix", "Fixed again", "i1")],
                still_down=[c("down", "Down", "i1")])
    items = h.select_items(f)
    kinds = [i.kind for i in items]
    assert kinds.count("safety") == 5 and kinds.count("work_order") == 3
    assert [i.source_id for i in items if i.kind == "safety"][0] == "a8"            # newest safety alarm first
    assert kinds.count("fix") == 0                                                    # i1 already listed as still down
    assert len({(i.source_kind, i.source_id) for i in items}) == len(items)


def test_every_item_has_a_source_and_link():
    f = h.Facts(stops=[c("loss", "Jam", "s1", 3)], work_orders=[c("work_order", "WO", "w1")])
    assert all(i.source_id and i.source_kind and i.href.startswith("/") for i in h.select_items(f))


def test_safety_tag_is_a_fixed_word_list():
    assert h.is_safety_alarm("E-STOP pressed") and h.is_safety_alarm("Door open", "Guard zone 2")
    assert h.is_safety_alarm("Light curtain broken") and h.is_safety_alarm("Interlock open")
    assert not h.is_safety_alarm("Low glue level") and not h.is_safety_alarm("Stopwatch drift")


def test_summary_is_a_fixed_sentence_from_the_numbers():
    f = h.Facts(stops=[c("loss", "Jam", "s1", 20)], still_down=[c("down", "x", "i1")])
    n = h.numbers_of(f)
    assert n["stop_count"] == 1 and n["stop_minutes"] == 20 and n["still_down"] == 1
    assert h.summary_of("B", n, h.select_items(f)) == "Shift B: 1 unplanned stop, 20 min of downtime. 1 still down. Biggest loss: Jam: 20 min in 1 stop."


def test_unacknowledged_is_overdue_after_thirty_minutes():
    now = T0
    got = h.waiting_from([(uuid4(), uuid4(), "A", "Ana", now - timedelta(minutes=29)),
                          (uuid4(), uuid4(), "B", "Ben", now - timedelta(minutes=31))], now)
    assert [(w.minutes_waiting, w.overdue) for w in got] == [(29, False), (31, True)]
