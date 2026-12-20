"""Real-plant data faults (brief 292): counters that wrap or reset, clocks that drift, readings that arrive twice or late,
tags in other units, gaps, and the clock-change nights.

Each mode takes the simulated shift (its ground truth) and returns the stream a real PLC would have produced, with the
ground truth kept alongside so a test can check that the guarded live numbers still match what really happened. Pure and
deterministic: no network, no clock. Synthetic data only; every number is simulated.
"""
from .modes import MODES, FaultedRun, apply_fault, clean_run, dst_night
from .stream import RawReading

__all__ = ["MODES", "FaultedRun", "RawReading", "apply_fault", "clean_run", "dst_night"]
