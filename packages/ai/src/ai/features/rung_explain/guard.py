"""Fixed guardrails for rung explanations (brief 92). No LLM.

Removed from any model output, sentence by sentence: forcing I/O or bits, bypassing / jumpering / overriding
anything, toggling or setting bits, online edits or other logic, preset or tag changes. The product is
read-only toward PLCs; an explanation only ever suggests looking and measuring after lockout.

Sources: OSHA 29 CFR 1910.147 (control of hazardous energy, lockout/tagout); OSHA 29 CFR 1910.212 and
ISO 13849-1 (guards and safety-related parts of control systems).
"""
from __future__ import annotations

import re

from pydantic import BaseModel


class SafetyNote(BaseModel):
    key: str
    text: str
    source: str


LOTO = SafetyNote(
    key="loto",
    text=("Lockout/tagout before any hands-on check: isolate and lock out every energy source (electrical, "
          "pneumatic, hydraulic, mechanical) and verify zero energy before you touch the machine."),
    source="OSHA 29 CFR 1910.147")
READ_ONLY = SafetyNote(
    key="read_only",
    text=("Never force I/O, toggle bits, jumper inputs, bypass guards or interlocks, or edit the program online "
          "to clear a fault. Find why the condition is false and fix that; logic changes go through your site's "
          "change process."),
    source="OSHA 29 CFR 1910.212; ISO 13849-1; product rule: read-only toward plant systems")

_UNSAFE = re.compile(
    r"\b(?:forc(?:e|ed|es|ing)|bypass\w*|by-pass\w*|jumper\w*|jump(?:ed|ing)?\s+(?:out|across|over|the)|"
    r"toggl\w*|override\w*|overrid\w*|defeat\w*|"
    r"online[\s-]+edit\w*|edit\w*\s+(?:the\s+)?(?:rung|logic|program|ladder|routine)|"
    r"(?:set|clear|reset|latch|unlatch|write)\s+(?:the\s+)?(?:bit|tag)\b|(?:set|clear|latch)\s+the\s+\w+\s+bit|"
    r"\bset\s+the\s+bit|write\s+(?:a\s+)?(?:1|0|true|false|value)\b|"
    r"(?:change|raise|lower|increase|decrease|modify|adjust)\w*\s+(?:the\s+)?(?:\w+\s+)?(?:preset|setpoint|"
    r"rung|logic|tag\s+value|program)|"
    r"(?:preset|setpoint)\s+of\s+\w+\s+to\b|"
    r"short(?:ing|ed)?\s+(?:out|across)|tie\s+(?:it\s+)?(?:in|on|high|low)|tape\s+(?:down|over))",
    re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def is_unsafe(text: str) -> bool:
    return bool(_UNSAFE.search(text or ""))


def strip_unsafe(text: str) -> tuple[str, int]:
    """Drop every sentence with unsafe advice. Returns (kept text, sentences dropped)."""
    kept, dropped = [], 0
    for s in _SENTENCE.split((text or "").strip()):
        if not s:
            continue
        if is_unsafe(s):
            dropped += 1
        else:
            kept.append(s)
    return " ".join(kept), dropped
