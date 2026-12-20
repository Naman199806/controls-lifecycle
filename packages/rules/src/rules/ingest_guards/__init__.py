"""Ingest guards (brief 292): the fixed rules that keep a real plant's counters, clocks, units and gaps from making OEE wrong.

Deterministic, no model, no clock, no I/O, read-only toward plant systems. Each guard that fires is recorded with its
reason (``GuardLog``) so the data-quality page can list it (``health_rows``).
"""
from .counters import CounterRule, CounterStep, normalise_counter
from .gaps import UNKNOWN, UNKNOWN_REASON, Gap, find_gaps, spans_with_unknown, unknown_minutes
from .models import GUARDS, Fired, GuardLog, Reading, health_rows
from .pipeline import GuardedCounter, GuardedMachine, guard_counter, guard_machine
from .timeline import Shift, ShiftCalendar, correct_drift, estimate_drift, local_to_utc, order_and_dedupe
from .units import Scaled, TagSpec, apply_spec

__all__ = ["CounterRule", "CounterStep", "normalise_counter", "UNKNOWN", "UNKNOWN_REASON", "Gap", "find_gaps",
           "spans_with_unknown", "unknown_minutes", "GUARDS", "Fired", "GuardLog", "Reading", "health_rows",
           "GuardedCounter", "GuardedMachine", "guard_counter", "guard_machine", "Shift", "ShiftCalendar", "correct_drift", "estimate_drift",
           "local_to_utc", "order_and_dedupe", "Scaled", "TagSpec", "apply_spec"]
