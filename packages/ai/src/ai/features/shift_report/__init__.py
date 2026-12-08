"""Shift report narrative (brief 93): five lines over facts built by fixed rules. Every line cites facts and
uses only their numbers; a person edits and signs. It never decides anything.
"""
from ai.features.shift_report.narrate import (
    FEATURE, LABEL, MAX_LINES, SYSTEM_PROMPT, AiStatus, Fact, NarrativeLine, NarrativeResult, ShiftContext, narrate,
    summary_text,
)

__all__ = ["AiStatus", "FEATURE", "Fact", "LABEL", "MAX_LINES", "NarrativeLine", "NarrativeResult", "SYSTEM_PROMPT",
           "ShiftContext", "narrate", "summary_text"]
