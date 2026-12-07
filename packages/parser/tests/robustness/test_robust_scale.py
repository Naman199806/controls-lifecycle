"""Very large exports: a synthetic 5,000-module L5X must parse in < 5 s and < 300 MB."""
from __future__ import annotations

import gc
import time
import tracemalloc

from parser import parse_aml, parse_gxworks_csv, parse_l5x
from robust_builders import aml_document, aml_element, assert_normalized, large_l5x

MODULES = 5_000
TIME_LIMIT_S = 5.0
MEMORY_LIMIT_BYTES = 300 * 1024 * 1024
CONFIG_BYTES = 4_096  # per I/O module: real exports carry config and connection tag data


def test_large_l5x_parses_within_time_budget():
    data = large_l5x(MODULES, CONFIG_BYTES)
    start = time.perf_counter()
    result = parse_l5x(data)
    elapsed = time.perf_counter() - start
    assert len(result.devices) == MODULES + 1          # + controller
    assert elapsed < TIME_LIMIT_S, f"{elapsed:.2f}s"
    assert_normalized(result.devices)
    assert len({(d.parent, d.name) for d in result.devices}) == len(result.devices)


def test_large_l5x_parses_within_memory_budget():
    data = large_l5x(MODULES, CONFIG_BYTES)
    gc.collect()
    tracemalloc.start()
    try:
        parse_l5x(data)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < MEMORY_LIMIT_BYTES, f"peak {peak / 2**20:.1f} MiB"


def test_large_l5x_from_path(tmp_path):
    path = tmp_path / "large.L5X"
    path.write_bytes(large_l5x(MODULES, CONFIG_BYTES))
    assert len(parse_l5x(path).devices) == MODULES + 1


def test_large_aml_and_gx_parse_within_time_budget():
    stations = "".join(
        aml_element(f"Rack_{s}", role="Rack", children="".join(
            aml_element(f"ST{s}_M{m}", order="6ES7 131-6BF01-0BA0", pos=str(m)) for m in range(10)))
        for s in range(MODULES // 10))
    rows = "Slot,Model Name,Start XY\n" + "".join(f"{i},RX40C7,{i * 16:04X}\n" for i in range(MODULES))
    start = time.perf_counter()
    aml = parse_aml(aml_document(stations))
    gx = parse_gxworks_csv(rows)
    elapsed = time.perf_counter() - start
    assert len(aml.devices) == len(gx.devices) == MODULES
    assert elapsed < TIME_LIMIT_S, f"{elapsed:.2f}s"
