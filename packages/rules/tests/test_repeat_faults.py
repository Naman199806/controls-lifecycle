"""Repeat faults without failure codes (brief 118): hand-checked groups from free-text work orders."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import pytest

from rules import repeat_faults as rf

T0 = datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc)


@dataclass(frozen=True)
class O:
    id: str
    machine: Optional[str]
    description: Optional[str]
    failure_code: Optional[str] = None
    machine_id: Optional[str] = None
    part_refs: tuple = ()
    day: int = 0

    @property
    def opened_at(self):
        return T0 + timedelta(days=self.day)


# The synthetic CMMS fixture's failure orders, as matched to the line's machines (hand-checked).
ORDERS = [
    O("10045", "Robot 4", "SRVO-062 BZAL alarm, replaced batteries", machine_id="m-r4", day=29),
    O("10032", "Robot 4", "srvo 062 battery alarm on rbt", machine_id="m-r4", day=13),
    O("10011", "Robot 4", "Robot 4 BZAL - SRVO062", machine_id="m-r4", day=-27),
    O("10050", "Filler 1", "Comms loss to filler HMI", machine_id="m-f1", day=31),
    O("10040", "Filler 1", "lost comms - filler hmi", machine_id="m-f1", day=19),
    O("10021", "Filler 1", "Communication lost filler HMI", machine_id="m-f1", day=-4),
    O("10038", "Filler 1", "Bottle jam at infeed", machine_id="m-f1", day=4),
    O("10047", "Conveyor 2", "Drive F004 undervoltage", machine_id="m-c2", part_refs=("25B-D010N104",), day=24),
    O("10022", "Conv 2 infeed", "VFD fault F4 undervoltage", day=0),
    O("10048", "Robot 5", "Gripper sensor fault", machine_id="m-r5", day=30),
    O("10044", "Ghost Wrapper", "Film break", day=27),
    O("10039", "Ghost Wrapper", "film broke again", day=17),
]


def _groups(orders=ORDERS, **kw):
    return {(g.machine, g.label): g for g in rf.group_orders(orders, **kw)}


def test_hand_checked_groups():
    g = _groups()
    assert set(g) == {
        ("Robot 4", "SRVO-062"), ("Filler 1", "comms loss hmi"), ("Filler 1", "bottle jam infeed"),
        ("Conveyor 2", "F4"), ("Conv 2 infeed", "F4"), ("Robot 5", "gripper sensor fault"),
        ("Ghost Wrapper", "film break"),
    }
    robot = g[("Robot 4", "SRVO-062")]
    assert (robot.basis, robot.by, robot.order_ids) == ("fault_code_in_text", "failure_code",
                                                        ("10011", "10032", "10045"))
    comms = g[("Filler 1", "comms loss hmi")]
    assert (comms.basis, comms.by, comms.order_ids) == ("description", "description", ("10021", "10040", "10050"))
    assert comms.words == ("comms", "loss", "hmi")
    film = g[("Ghost Wrapper", "film break")]
    assert film.order_ids == ("10039", "10044") and film.machine_id is None
    assert g[("Conveyor 2", "F4")].parts == ("25B-D010N104",)


def test_repeats_and_order_does_not_matter():
    reps = rf.repeat_groups(ORDERS)
    assert [(g.machine, g.label, g.occurrences) for g in reps] == [
        ("Filler 1", "comms loss hmi", 3), ("Robot 4", "SRVO-062", 3), ("Ghost Wrapper", "film break", 2)]
    shuffled = list(ORDERS)
    random.Random(7).shuffle(shuffled)
    assert rf.repeat_groups(shuffled) == reps


def test_the_same_fault_split_across_two_names_joins_once_the_alias_is_confirmed():
    # "Conv 2 infeed" confirmed as Conveyor 2: the caller passes the machine, the F4 drive fault repeats
    fixed = [O(o.id, "Conveyor 2", o.description, machine_id="m-c2", part_refs=o.part_refs, day=o.day)
             if o.machine == "Conv 2 infeed" else o for o in ORDERS]
    g = _groups(fixed)[("Conveyor 2", "F4")]
    assert g.order_ids == ("10022", "10047") and g.occurrences == 2


@pytest.mark.parametrize("text,codes", [
    ("SRVO-062 BZAL alarm", ("SRVO-062",)), ("srvo 62 again", ("SRVO-062",)), ("SRVO062", ("SRVO-062",)),
    ("Drive F004 undervoltage", ("F4",)), ("F4 trip", ("F4",)), ("SINAMICS F07801 then A07910", ("F7801", "A7910")),
    ("Error 21 on HMI", ("ERR-21",)), ("ALM#12 and alarm 12", ("ALM-12",)), ("fault code 5", ("CODE-5",)),
    ("Bin A-01-02, a 2 inch hose", ()), ("E-stop pressed", ()), ("Robot 4 down", ()),
])
def test_codes_in_text(text, codes):
    assert rf.codes_in_text(text) == codes


def test_description_words_fold_synonyms_and_drop_the_machine():
    assert rf.description_words("Comms loss to filler HMI", machine="Filler 1") == ("comms", "loss", "hmi")
    assert rf.description_words("lost communication w/ RBT", machine="Robot 4") == ("loss", "comms")
    assert rf.description_words("Replaced 1756-ENBT after comm fault") == ("comms", "fault")
    assert rf.parts_in_text("Replaced 1756-ENBT/A after comm fault") == ("1756-ENBT",)


def test_own_failure_code_wins_and_is_normalised():
    orders = [O("1", "Filler 1", "Comms loss", failure_code="COMM-LOSS"),
              O("2", "Filler 1", "comm lost", failure_code="commloss", day=1),
              O("3", "Filler 1", "SRVO-062 battery", failure_code="BATT", day=2)]
    g = rf.group_orders(orders)
    assert [(x.basis, x.key, x.order_ids) for x in g] == [("failure_code", "COMMLOSS", ("1", "2")),
                                                          ("failure_code", "BATT", ("3",))]


def test_confirmed_code_map_applies_longest_pattern():
    cmap = [rf.CodeMapEntry("comms loss", "COMMS"), rf.CodeMapEntry("comms hmi loss", "HMI-COMMS")]
    g = _groups(code_map=cmap)
    hmi = g[("Filler 1", "HMI-COMMS")]
    assert (hmi.basis, hmi.by, hmi.order_ids) == ("failure_code_map", "failure_code", ("10021", "10040", "10050"))
    # fault codes in text still win over the map
    assert ("Robot 4", "SRVO-062") in g


def test_suggestions_for_description_repeats_only():
    sug = rf.suggest_failure_codes(rf.group_orders(ORDERS))
    assert [(s.pattern, s.code, s.occurrences, s.machines, s.order_ids) for s in sug] == [
        ("comms hmi loss", "COMMS-LOSS-HMI", 3, ("Filler 1",), ("10021", "10040", "10050")),
        ("break film", "FILM-BREAK", 2, ("Ghost Wrapper",), ("10039", "10044")),
    ]
    # once confirmed, the suggestion is a map entry and the orders group by it
    cmap = [rf.CodeMapEntry(s.pattern, s.code) for s in sug]
    g = _groups(code_map=cmap)
    assert g[("Filler 1", "COMMS-LOSS-HMI")].basis == "failure_code_map"
    assert rf.suggest_failure_codes(rf.group_orders(ORDERS, code_map=cmap)) == []


def test_empty_and_odd_inputs():
    assert rf.group_orders([]) == []
    g = rf.group_orders([O("1", None, None), O("2", None, "", day=1)])
    assert [(x.machine, x.label, x.order_ids) for x in g] == [("Unmatched asset", "no description", ("1", "2"))]
    assert rf.jaccard([], []) == 1.0
