import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import load  # noqa: E402

m = load(__file__)


@pytest.mark.parametrize("tag", ["RejectCount", "Filler3.Rej_Cnt", "Program:Filler.REJECT_QTY", "RejCount"])
def test_reject_counters_are_suggested(tag):
    assert m.suggest_role(tag) == "reject_count"


@pytest.mark.parametrize("tag", ["RejectGate_Open", "RejectDiverter_Cmd", "Reject_Reason_Text"])
def test_a_reject_gate_is_not_a_counter(tag):
    assert m.suggest_role(tag) is None


@pytest.mark.parametrize("tag,role", [("GoodCount", "good_count"), ("FaultCode", "fault_code"), ("Speed", "speed"),
                                      ("Line1.State", "run_state")])
def test_the_old_rules_still_work(tag, role):
    assert m.suggest_role(tag) == role


def test_no_rule_can_write_anything():
    assert all(isinstance(role, str) for _, role in m.RULES)   # a role names what to READ; there is no "setpoint" role
    assert "setpoint" not in {role for _, role in m.RULES}
