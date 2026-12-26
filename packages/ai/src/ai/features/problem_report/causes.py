"""Candidate root causes for the fishbone (6M), suggested from the incident log, similar past incidents,
approved reports and manual pages. Suggestions only: each arrives with status "suggested" and a person
accepts (with evidence) or rejects it. Uncited, non-6M, duplicate and unsafe suggestions are dropped.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from rules.problem_solving import SIX_M

from ai.core import claims
from ai.core.llm import LLMClient, Usage

from ._common import AiStatus, Fact, call_json, cited, clean, fact_lines, known, sources_of, unsafe, wrong_figure

CAUSES_FEATURE = "problem_report_causes"
MAX_CAUSES = 8
MAX_TOKENS = 1500
MAX_CAUSE = 300

CAUSES_SYSTEM_PROMPT = f"""You help an engineer find the root cause of a machine problem with a fishbone
(Ishikawa) diagram. You get the problem (the effect) and facts: this incident's log, similar past incidents,
approved problem-solving reports and manual pages. Every fact starts with its id in brackets.

Suggest up to {MAX_CAUSES} candidate causes a person should check. Each has a category from the 6M
({", ".join(SIX_M)}), a short text, and "cites": the ids of the facts that point to it. Prefer causes
that past approved reports confirmed on the same machine or fault code. Only suggest; a person decides.
Never say a part is compatible or safe to install, never advise bypassing a safety function, and never
suggest writing to a PLC, robot or drive.
Reply with one JSON object and nothing else:
{{"causes": [{{"category": str, "text": str, "cites": [str]}}]}}
"""


@dataclass(frozen=True)
class SuggestedCause:
    category: str
    text: str
    cites: tuple[Fact, ...]


@dataclass(frozen=True)
class DroppedCause:
    text: str
    reason: str


@dataclass(frozen=True)
class CauseSuggestions:
    causes: tuple[SuggestedCause, ...]
    dropped: tuple[DroppedCause, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    calls: int = 0
    figures: tuple[claims.Row, ...] = ()


def suggest_causes(llm: Optional[LLMClient], effect: str, facts: tuple[Fact, ...]) -> CauseSuggestions:
    if llm is None:
        return CauseSuggestions((), ai_status="not_configured",
                                message="No AI provider is configured: add causes by hand or configure one.")
    ks = known(facts)
    if not ks:
        return CauseSuggestions((), ai_status="no_evidence", message="No facts to suggest causes from yet.")
    prompt = "\n".join([f"Effect: {clean(effect, 500) or 'not stated'}", "Facts:", *fact_lines(ks)])
    got = call_json(llm, prompt, CAUSES_SYSTEM_PROMPT, "causes", MAX_TOKENS, "problem_report_causes_failed")
    if got.status != "ok" or not isinstance(got.value, list):
        return CauseSuggestions((), ai_status="failed", message="The AI provider did not give usable suggestions.",
                                model=got.model, usage=got.usage, calls=got.calls)
    kept: list[SuggestedCause] = []
    dropped: list[DroppedCause] = []
    seen: set[str] = set()
    sources, table = sources_of(ks, effect=clean(effect, 500)), []
    for raw in got.value:
        if not isinstance(raw, dict):
            continue
        text = clean(raw.get("text"), MAX_CAUSE)
        if not text:
            continue
        if raw.get("category") not in SIX_M:
            dropped.append(DroppedCause(text, f"category {raw.get('category')!r} is not one of the 6M"))
            continue
        why = unsafe(text)
        if why:
            dropped.append(DroppedCause(text, why))
            continue
        cites = cited(raw.get("cites"), ks)
        if not cites:
            dropped.append(DroppedCause(text, "cites no fact it was given"))
            continue
        why = wrong_figure(text, cites, sources)
        if why:
            dropped.append(DroppedCause(text, why))
            table += sources.quoted(f.id for f in cites)
            continue
        if text.casefold() in seen:
            dropped.append(DroppedCause(text, "duplicate"))
            continue
        if len(kept) >= MAX_CAUSES:
            dropped.append(DroppedCause(text, f"more than {MAX_CAUSES} suggestions"))
            continue
        seen.add(text.casefold())
        kept.append(SuggestedCause(raw["category"], text, tuple(cites)))
    return CauseSuggestions(tuple(kept), tuple(dropped), "ok", model=got.model, usage=got.usage, calls=got.calls,
                            figures=tuple(dict.fromkeys(table)))


__all__ = ["CAUSES_FEATURE", "CAUSES_SYSTEM_PROMPT", "MAX_CAUSES", "CauseSuggestions", "DroppedCause",
           "SuggestedCause", "suggest_causes"]
