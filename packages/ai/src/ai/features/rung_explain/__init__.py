"""Rung explanation (brief 92): plain-language "this fault turns on when ...; right now ... is false".

AI proposes and explains a deterministic fault trace (``rules.fault_trace``); it never decides anything.
Fixed rules around the model: citations must name a rung of the trace, advice to force, bypass, jumper, toggle
bits or edit online is removed, every answer carries the lockout/tagout reminder, and "right now" is only
stated from current live values.
"""
from ai.features.rung_explain.explain import (
    AI_LABEL, FEATURE, RULE_LABEL, SYSTEM_PROMPT, RungExplanation, SafetyNote, TokenUsage, explain_rung,
)
from ai.features.rung_explain.guard import LOTO, READ_ONLY, is_unsafe, strip_unsafe

__all__ = ["AI_LABEL", "FEATURE", "LOTO", "READ_ONLY", "RULE_LABEL", "RungExplanation", "SYSTEM_PROMPT",
           "SafetyNote", "TokenUsage", "explain_rung", "is_unsafe", "strip_unsafe"]
