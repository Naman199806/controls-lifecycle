"""Explain a fault trace in plain words, cited to program/routine/rung (brief 92).

Input is a deterministic ``rules.fault_trace.FaultTrace``; the model only rewords it. Without a provider, or when
the model's output fails the fixed checks, the explanation is generated from the trace alone and labelled so.
"""
from __future__ import annotations

import json
from typing import Literal, Optional

from pydantic import BaseModel, Field

from ai.core.llm import LLMClient, Message
from ai.core.structured import StructuredOutputError, complete_json
from rules import fault_trace as ft

from .guard import LOTO, READ_ONLY, SafetyNote, strip_unsafe

FEATURE = "rung_explain"
AI_LABEL = "AI suggestion · needs review"
RULE_LABEL = "Generated from the logic, no AI"
MAX_TOKENS = 900
MAX_CHECKS = 5

SYSTEM_PROMPT = (
    "You explain PLC ladder logic to a maintenance technician standing at a faulted machine. You get a fault "
    "trace computed from the PLC program: the rungs that turn the fault on, their conditions resolved to I/O "
    "addresses and modules, and live values when a collector is connected. Explain in plain words when the "
    "fault turns on and, only from values marked current, which condition is true or false right now. "
    "Cite every rung you mention exactly as given (for example 'MainProgram/Faults rung 1'). "
    "Checks are things to look at or measure after lockout/tagout. "
    "Never suggest forcing I/O, toggling or setting bits, jumpering, bypassing or overriding anything, online "
    "edits, or changing presets, setpoints or logic. Never say a part is compatible or safe to install. "
    "If the facts do not say something, do not guess it."
)


class _Draft(BaseModel):
    summary: str = Field(min_length=1, max_length=1500)
    right_now: str = Field(default="", max_length=800)
    checks: list[str] = Field(default_factory=list, max_length=10)
    citations: list[str] = Field(default_factory=list, max_length=20)


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class RungExplanation(BaseModel):
    label: str
    ai_status: Literal["ok", "not_configured", "invalid_output", "nothing_to_explain"]
    summary: str
    right_now: str
    checks: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    safety: list[SafetyNote] = Field(default_factory=lambda: [LOTO, READ_ONLY])
    dropped: int = Field(default=0, description="Sentences removed by the safety rules")
    model: Optional[str] = None
    usage: TokenUsage = Field(default_factory=TokenUsage)


# ---- facts ------------------------------------------------------------------------------------

def _op_fact(o: ft.OperandView) -> dict:
    d: dict = {"operand": o.text}
    for k in ("description", "member_note", "address", "module", "catalog_number", "preset"):
        v = getattr(o, k)
        if v not in (None, ""):
            d[k] = v
    if o.freshness == "current":
        d["value"], d["value_ts"] = o.value, o.value_ts.isoformat() if o.value_ts else None
    elif o.freshness == "stale":
        d["value_stale"] = True
    return d


def _rung_fact(r: ft.RungTrace) -> dict:
    return {"citation": r.citation, "comment": r.comment, "text": r.text, "role": r.role,
            "instruction": r.instruction, "feeds": r.feeds, "energized_now": r.energized,
            "conditions": [{"condition": c.text, "kind": c.kind, "passes_now": c.passes, "effect": c.effect,
                            "operands": [_op_fact(o) for o in c.operands]} for c in r.conditions]}


def _facts(t: ft.FaultTrace) -> str:
    return json.dumps({
        "fault_code": t.fault_code, "tag": t.tag,
        "tag_description": t.tag_view.description if t.tag_view else None,
        "fault_active_now": t.fault_active, "live_connected": t.live.connected,
        "stale_after_seconds": t.live.stale_after_s,
        "turned_on_by": [_rung_fact(r) for r in t.setters],
        "upstream": [_rung_fact(r) for r in t.upstream],
        "turned_off_by": [r.citation for r in t.resetters],
        "modules": [{"module": p.module, "catalog_number": p.catalog_number, "tags": p.tags} for p in t.parts],
    }, default=str, indent=1)


# ---- deterministic text -------------------------------------------------------------------------

def _has_current(t: ft.FaultTrace) -> bool:
    return any(o.freshness == "current" for r in [*t.setters, *t.upstream] for c in r.conditions for o in c.operands)


def _rule_summary(t: ft.FaultTrace) -> str:
    parts = []
    for r in t.setters:
        conds = " and ".join(c.text for c in r.conditions) or "the rung is true"
        parts.append(f"{t.fault_code} ({t.tag}) turns on in {r.citation} when {conds}.")
    for r in t.upstream:
        conds = " and ".join(c.text for c in r.conditions) or "the rung is true"
        parts.append(f"{r.feeds} comes from {r.citation}, when {conds}.")
    if t.resetters:
        parts.append("It is turned off in " + ", ".join(r.citation for r in t.resetters) + ".")
    return " ".join(parts) or f"No rung in the program turns {t.tag} on."


def _rule_right_now(t: ft.FaultTrace) -> str:
    if not t.live.connected:
        return "No live values: connect a collector to see which condition is true or false right now."
    if not _has_current(t):
        return (f"No live values newer than {t.live.stale_after_s} s for these conditions, so nothing is "
                "stated about right now.")
    lines = []
    for r in [*t.setters, *t.upstream]:
        for c in r.conditions:
            if c.effect in ("causing", "blocking"):
                verb = "is true (passing)" if c.effect == "causing" else "is false (blocking)"
                lines.append(f"{c.text} {verb} in {r.citation}")
    return ("Right now: " + "; ".join(lines) + ".") if lines else "Right now no condition could be evaluated."


def _citations(t: ft.FaultTrace) -> set[str]:
    return {r.citation for r in [*t.setters, *t.upstream, *t.resetters]}


def _fallback(t: ft.FaultTrace, status: str, dropped: int = 0, model: Optional[str] = None,
              usage: Optional[TokenUsage] = None) -> RungExplanation:
    cites = [r.citation for r in [*t.setters, *t.upstream]]
    return RungExplanation(label=RULE_LABEL, ai_status=status, summary=_rule_summary(t),  # type: ignore[arg-type]
                           right_now=_rule_right_now(t), citations=cites, dropped=dropped, model=model,
                           usage=usage or TokenUsage())


# ---- entry point --------------------------------------------------------------------------------

def explain_rung(llm: Optional[LLMClient], trace: ft.FaultTrace) -> RungExplanation:
    """Explain one fault trace. Never raises for model trouble: falls back to the rule summary."""
    if trace.status != "ok" or not trace.tag or not (trace.setters or trace.resetters):
        return RungExplanation(label=RULE_LABEL, ai_status="nothing_to_explain",
                               summary=trace.message or "Nothing to explain: no tag was resolved for this fault.",
                               right_now="")
    if llm is None:
        return _fallback(trace, "not_configured")
    try:
        draft, resp = complete_json(llm, [Message(role="user", text="Fault trace facts:\n" + _facts(trace))],
                                    _Draft, system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS)
    except StructuredOutputError as exc:
        u = TokenUsage(input_tokens=sum(r.usage.input_tokens for r in exc.responses),
                       output_tokens=sum(r.usage.output_tokens for r in exc.responses))
        return _fallback(trace, "invalid_output", usage=u)
    usage = TokenUsage(input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens)
    allowed = _citations(trace)
    cites = list(dict.fromkeys(c.strip() for c in draft.citations if c.strip() in allowed))
    summary, d1 = strip_unsafe(draft.summary)
    right_now, d2 = strip_unsafe(draft.right_now)
    checks, d3 = [], 0
    for c in draft.checks:
        kept, d = strip_unsafe(c)
        d3 += d
        if kept:
            checks.append(kept)
    dropped = d1 + d2 + d3
    if not cites or not summary:
        return _fallback(trace, "invalid_output", dropped, resp.model or None, usage)
    if not _has_current(trace):
        right_now = _rule_right_now(trace)
    return RungExplanation(label=AI_LABEL, ai_status="ok", summary=summary,
                           right_now=right_now or _rule_right_now(trace), checks=checks[:MAX_CHECKS],
                           citations=cites, dropped=dropped, model=resp.model or None, usage=usage)
