"""match_installed_base at plant scale: same answers as the reference algorithm, without O(devices x items)."""
from __future__ import annotations

import random
import time
from decimal import Decimal

from parser import Device, StoreroomItem, match_installed_base
from parser.inventory.storeroom import Match, _bins, _vendor_conflict

BASES = ["1756-IB16", "1756-OB16E", "1756-IF8", "1734-IB8", "20G1ANC022JN0NNNNN", "1756-EN2T"]
VENDORS = ["Rockwell Automation", "Siemens", "Mitsubishi Electric", "", "Acme Spares Ltd"]


def reference(devices, items):
    """The original nested-loop matcher, kept here as the oracle."""
    items = list(items)
    out = []
    for dev in devices:
        base, series = dev.catalog_number, dev.series
        same_base = [i for i in items if i.catalog_number == base
                     and i.qty_on_hand > 0 and not _vendor_conflict(dev, i)]
        exact = [i for i in same_base if i.series == series]
        other = [i for i in same_base if i.series != series]
        if exact:
            out.append(Match(dev.name, base, series, "exact",
                             qty_available=sum(i.qty_on_hand for i in exact), bins=_bins(exact)))
        elif other:
            out.append(Match(dev.name, base, series, "series_mismatch",
                             mismatch_series=sorted({i.series for i in other}, key=lambda s: s or ""),
                             mismatch_qty=sum(i.qty_on_hand for i in other), mismatch_bins=_bins(other)))
        else:
            out.append(Match(dev.name, base, series, "no_spare"))
    return out


def _device(rng, i):
    base = rng.choice(BASES + ["NO-STOCK-1"])
    series = rng.choice(["A", "B", None])
    return Device(name=f"D{i}", catalog_number=base, series=series,
                  raw_catalog_number=f"{base}/{series}" if series else base, vendor=rng.choice(VENDORS),
                  firmware=None, parent=None, slot=None, address=None, keying=None)


def _item(rng, i, catalog_share=6 / 7):
    base = rng.choice(BASES) if rng.random() < catalog_share else f"FILLER-{i}"
    series = rng.choice(["A", "B", "C", None])
    return StoreroomItem(catalog_number=base, raw_catalog_number=base, series=series, description=None,
                         manufacturer=rng.choice(VENDORS) or None, qty_on_hand=rng.randint(0, 3),
                         bin_location=rng.choice([None, f"B{i % 7}"]), min_qty=None, unit_cost=Decimal(1))


def test_matches_reference_on_random_inputs():
    for seed in range(40):
        rng = random.Random(seed)
        devices = [_device(rng, i) for i in range(rng.randint(0, 60))]
        items = [_item(rng, i) for i in range(rng.randint(0, 300))]
        assert match_installed_base(devices, items) == reference(devices, items), seed


def test_items_may_be_a_one_shot_iterator():
    rng = random.Random(7)
    devices = [_device(rng, i) for i in range(20)]
    items = [_item(rng, i) for i in range(100)]
    assert match_installed_base(devices, iter(items)) == reference(devices, items)


def test_300_devices_against_5000_items_is_fast():
    rng = random.Random(1)
    devices = [_device(rng, i) for i in range(300)]
    items = [_item(rng, i, catalog_share=0.15) for i in range(5000)]  # like a real storeroom
    assert match_installed_base(devices, items) == reference(devices, items)
    took = []
    for _ in range(5):                 # the best of five: one pause on a busy runner is not the code being slow
        t0 = time.perf_counter()
        match_installed_base(devices, items)
        took.append(time.perf_counter() - t0)
    # The nested loop takes ~150-300 ms here; grouping by base number takes a few ms.
    assert min(took) < 0.05
