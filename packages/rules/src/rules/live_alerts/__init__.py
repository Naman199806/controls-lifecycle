"""Alerts people trust, live (brief 290). Deterministic rules with cited thresholds, routing, and quieting."""
from .model import DEPARTMENT_FOR, KINDS, LABELS, Candidate, Source
from .quiet import MAX_SNOOZE_HOURS, Alert, Choice, hidden, one_per_hour, state_of, visible
from .routing import Person, on_shift, recipients
from .rules import FaultFact, OeeSample, StopFact, TagFact, long_stops, oee_below_target, quiet_tags, repeat_faults
from .thresholds import HISTORY_WEEKS, VERSION, p90, stop_threshold
from .weekly import Handled, usefulness_pct, weekly_line

__all__ = ["DEPARTMENT_FOR", "KINDS", "LABELS", "Candidate", "Source", "Alert", "Choice", "hidden", "one_per_hour",
           "state_of", "visible", "Person", "on_shift", "recipients", "FaultFact", "OeeSample", "StopFact", "TagFact",
           "long_stops", "oee_below_target", "quiet_tags", "repeat_faults", "VERSION", "p90", "stop_threshold",
           "MAX_SNOOZE_HOURS", "HISTORY_WEEKS", "Handled", "usefulness_pct", "weekly_line"]
