"""store.availability pure parts: request keys and the assembler (no database)."""
from __future__ import annotations

import uuid
from datetime import date

import pytest

from store.availability import (
    MAX_PARTS, InstalledRow, LifecycleFact, ShelfRow, assemble, request_keys,
)
from store.errors import StoreInvalidInput

P1, P2 = uuid.UUID(int=1), uuid.UUID(int=2)
SRC = "https://vendor.example/lifecycle/1756-IB16"


def shelf(raw, qty, room="Storeroom A", plant=P1, plant_name="Plant 1", bin_="12", mfr="Rockwell Automation",
          min_qty=None, rid=None):
    return ShelfRow(storeroom_id=rid or uuid.uuid5(uuid.NAMESPACE_URL, room), storeroom_name=room, plant_id=plant,
                    plant_name=plant_name if plant else None, bin=bin_, raw_catalog_number=raw,
                    manufacturer=mfr, quantity=qty, min_qty=min_qty)


def inst(raw, machine="Press 1", plant=P1, vendor="Rockwell Automation", i=0):
    return InstalledRow(device_id=uuid.uuid5(uuid.NAMESPACE_URL, f"{raw}/{machine}/{i}"), device_name=f"Slot {i}",
                        machine_id=uuid.uuid5(uuid.NAMESPACE_URL, machine), machine_name=machine, plant_id=plant,
                        plant_name="Plant 1" if plant == P1 else "Plant 2", raw_catalog_number=raw, vendor=vendor)


def test_request_keys_normalize_and_dedupe():
    keys = request_keys([" 1756-ib16 / a ", "1756-IB16/A", "1756-L61", ""])
    assert [(k.requested, k.catalog_number, k.series) for k in keys] == [
        ("1756-ib16 / a", "1756-IB16", "A"), ("1756-L61", "1756-L61", None)]


def test_request_keys_limit():
    with pytest.raises(StoreInvalidInput):
        request_keys([f"PART-{i}" for i in range(MAX_PARTS + 1)])


def test_assemble_counts_same_base_and_compatible_series():
    [key] = request_keys(["1756-IB16/A"])
    rows = [shelf("1756-IB16/A", 3), shelf("1756-IB16", 1, room="Storeroom B", bin_=None),
            shelf("1756-IB16/B", 4, room="Storeroom C"), shelf("1756-IB32/A", 9)]
    [part] = assemble([key], rows, [], {})
    assert sum(r.quantity for r in part.shelf) == 4            # series A + no series
    assert sum(r.quantity for r in part.other_series) == 4     # series B: never counted
    assert part.lifecycle is None


def test_assemble_no_series_requested_counts_every_series():
    [key] = request_keys(["1756-IB16"])
    [part] = assemble([key], [shelf("1756-IB16/A", 3), shelf("1756-IB16/B", 2)], [], {})
    assert sum(r.quantity for r in part.shelf) == 5 and part.other_series == ()


def test_assemble_ignores_negative_and_other_parts_and_keeps_zero_rows():
    [key] = request_keys(["1756-IB16/A"])
    [part] = assemble([key], [shelf("1756-IB16/A", -2), shelf("1756-IB16/A", 0, room="B")], [], {})
    assert [r.quantity for r in part.shelf] == [0, 0]


def test_assemble_installed_and_lifecycle():
    k1, k2 = request_keys(["1756-IB16/A", "1756-L61/B"])
    lc = LifecycleFact(catalog_number="1756-IB16", series=None, manufacturer="Rockwell Automation",
                       status="end_of_life", source_url=SRC, checked_on=date(2026, 12, 1), last_time_buy=None)
    lc_b = LifecycleFact(catalog_number="1756-L61", series="A", manufacturer="Rockwell Automation",
                         status="discontinued", source_url=SRC, checked_on=date(2026, 12, 1), last_time_buy=None)
    parts = assemble([k1, k2], [], [inst("1756-IB16/A", i=0), inst("1756-IB16/A", i=1), inst("1756-L61/B")],
                     {("1756-IB16", None): lc, ("1756-L61", "A"): lc_b})
    assert len(parts[0].installed) == 2 and parts[0].lifecycle == lc     # base-number record applies
    assert len(parts[1].installed) == 1 and parts[1].lifecycle is None   # another series' record does not
