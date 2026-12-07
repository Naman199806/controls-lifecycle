"""Deterministic matching of work orders to machines (asset name) and devices (catalog number)."""
from datetime import datetime, timezone

import pytest

from parser.workorders import DeviceCandidate, MachineCandidate, WorkOrder, WorkOrderMatcher, match_work_orders

T = datetime(2025, 1, 1, tzinfo=timezone.utc)

MACHINES = [
    MachineCandidate(id="m-press", name="Press Line 1"),
    MachineCandidate(id="m-packer", name="Packer 3"),
    MachineCandidate(id="m-packer-old", name="Packer 3 Old Frame"),
    MachineCandidate(id="m-filler", name="FILLER-2"),
    MachineCandidate(id="m-conv-a", name="Conveyor 7 North"),
    MachineCandidate(id="m-conv-b", name="Conveyor 7 South"),
]
DEVICES = [
    DeviceCandidate(id="d-enbt-press", machine_id="m-press", name="ENET1", catalog_number="1756-ENBT", series="A"),
    DeviceCandidate(id="d-enbt-pack", machine_id="m-packer", name="ENET2", catalog_number="1756-ENBT", series="B"),
    DeviceCandidate(id="d-drive", machine_id="m-packer", name="VFD1", catalog_number="25B-D010N104", series=None),
    DeviceCandidate(id="d-ib16-1", machine_id="m-press", name="IN1", catalog_number="1756-IB16", series=None),
    DeviceCandidate(id="d-ib16-2", machine_id="m-press", name="IN2", catalog_number="1756-IB16", series=None),
]


def wo(asset=None, part=None, series=None, ext="W1"):
    return WorkOrder(external_id=ext, opened_at=T, closed_at=None, asset_ref=asset, part_ref=part,
                     part_series=series, raw_part_ref=part, description=None, failure_code=None,
                     downtime_minutes=None, type="corrective", source_row=2)


def m(order):
    return WorkOrderMatcher(MACHINES, DEVICES).match(order)


@pytest.mark.parametrize("asset,machine,method", [
    ("FILLER-2", "m-filler", "exact"),
    ("Press Line 1", "m-press", "exact"),
    ("PRESS-LINE-01", "m-press", "normalized"),
    ("press line 1", "m-press", "normalized"),
    ("Line 1 Press", "m-press", "token"),          # same tokens, different order
    ("Press 1", None, None),                        # 2/3 tokens: below the 0.75 threshold
    ("Conveyor 7", None, None),                     # ties between North and South: never guess
    ("Packer 3", "m-packer", "exact"),              # exact wins over a token superset
    ("Bakery oven", None, None),
])
def test_machine_matching(asset, machine, method):
    r = m(wo(asset=asset))
    assert r.machine_id == machine and r.machine_method == method


def test_token_score_reported():
    r = m(wo(asset="Line 1 Press"))
    assert r.machine_score == 1.0
    assert m(wo(asset="FILLER-2")).machine_score == 1.0


def test_device_by_catalog_restricted_to_matched_machine():
    r = m(wo(asset="Press Line 1", part="1756-ENBT"))
    assert (r.device_id, r.device_method, r.machine_id) == ("d-enbt-press", "catalog", "m-press")


def test_device_by_catalog_and_series_when_machine_unknown():
    r = m(wo(part="1756-ENBT", series="B"))
    assert (r.device_id, r.device_method) == ("d-enbt-pack", "catalog_series")
    assert (r.machine_id, r.machine_method) == ("m-packer", "via_device")


def test_ambiguous_device_left_for_review():
    r = m(wo(part="1756-ENBT"))
    assert r.device_id is None and r.machine_id is None and not r.matched
    assert "2 devices" in r.reason
    r = m(wo(asset="Press Line 1", part="1756-IB16"))
    assert r.device_id is None and r.machine_id == "m-press" and r.matched
    assert "2 devices" in r.reason


def test_unique_catalog_anywhere():
    r = m(wo(part="25B-D010N104"))
    assert r.device_id == "d-drive" and r.machine_id == "m-packer"


def test_device_on_other_machine_is_not_used():
    # the part is only installed on the packer; a press work order must not attach to it
    r = m(wo(asset="Press Line 1", part="25B-D010N104"))
    assert r.machine_id == "m-press" and r.device_id is None


def test_unmatched_kept_with_reason():
    r = m(wo(asset="Bakery oven", part="9999-XYZ"))
    assert not r.matched and r.reason


def test_batch_is_order_preserving_and_deterministic():
    orders = [wo(asset="FILLER-2", ext="a"), wo(asset="nope", ext="b"), wo(part="25B-D010N104", ext="c")]
    a = match_work_orders(orders, MACHINES, DEVICES)
    b = match_work_orders(orders, list(reversed(MACHINES)), list(reversed(DEVICES)))
    assert [x.machine_id for x in a] == ["m-filler", None, "m-packer"]
    assert a == b


def test_threshold_is_configurable():
    r = WorkOrderMatcher(MACHINES, DEVICES, threshold=0.6).match(wo(asset="Press 1"))
    assert r.machine_id == "m-press" and r.machine_method == "token"
    with pytest.raises(ValueError):
        WorkOrderMatcher(MACHINES, DEVICES, threshold=0)
