"""Roadmap executive summary: one paragraph for a VP of operations or a CFO, citing the plan's numbers.

One bounded call. The model sees the facts rules.roadmap computed (each with an id like [F3]) and replies
with JSON: {"paragraph": str, "cites": [ids]}. Fixed post-checks decide whether the paragraph is kept:

* it cites at least one fact, and only ids it was given;
* every number written in the paragraph appears in a fact it cites (so no invented or uncited money,
  risk or year); a number may be written with or without thousands separators;
* it never says a part is compatible, equivalent or safe to install, and never promises an outcome.

A paragraph that fails a check is dropped whole (status "failed" with the reason); the plan, its numbers
and its PDF stay as they are. AI explains; the money and the order come from rules.roadmap and a person.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal, Optional, Sequence

from ai.core.llm import LLMClient, Message, Usage
from ai.core.structured import strip_code_fences

log = logging.getLogger(__name__)

FEATURE = "roadmap_summary"
LABEL = "AI suggestion · needs review · every number is cited"
MAX_FACTS = 40
MAX_PARAGRAPH = 1200
MAX_TOKENS = 600

AiStatus = Literal["ok", "not_configured", "failed"]

SYSTEM_PROMPT = """You write the executive summary paragraph of a controls obsolescence and capex roadmap for a
VP of operations or a CFO. You are given facts, each with an id in brackets like [F3], computed by fixed rules
from the plant's lifecycle data, prices, estimates and downtime records.
Write ONE paragraph of 2 to 4 plain sentences: what is migrated and when, what it costs, how much risk drops,
and what is left unfunded if a fact says so. Use only numbers that appear in the facts, written exactly as
given, and list the ids of every fact you used in "cites". Do not compute new numbers (no sums, percentages
or differences). Never say a part is compatible, equivalent or safe to install, and never promise results.
Reply with one JSON object and nothing else: {"paragraph": str, "cites": [str]}
"""

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_FORBIDDEN = re.compile(r"\b(compatib\w*|equivalent|safe to install|drop[- ]in replacement|guarantee\w*)\b", re.I)


@dataclass(frozen=True)
class Fact:
    id: str
    label: str
    value: str


@dataclass(frozen=True)
class SummaryResult:
    text: Optional[str] = None
    cites: tuple[Fact, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)


def _norm(n: str) -> str:
    n = n.replace(",", "")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n


def _numbers(text: str) -> list[str]:
    return [m.group(0).rstrip(",.") for m in _NUM.finditer(text)]


def _prompt(facts: Sequence[Fact], scope: str) -> str:
    lines = [f"Roadmap for: {scope}", "Facts:"]
    lines += [f"[{f.id}] {f.label}: {f.value}" for f in facts]
    return "\n".join(lines)


def _parse(text: str) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(strip_code_fences(text))
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def check(paragraph: str, cite_ids: Sequence[str], facts: Sequence[Fact]) -> tuple[Optional[str], tuple[Fact, ...]]:
    """(reason it fails or None, the cited facts). Pure: the fixed post-check."""
    by_id = {f.id: f for f in facts}
    cited = tuple(by_id[c] for c in dict.fromkeys(cite_ids) if c in by_id)
    if not paragraph.strip():
        return "empty paragraph", cited
    if len(paragraph) > MAX_PARAGRAPH:
        return f"paragraph longer than {MAX_PARAGRAPH} characters", cited
    if not cited:
        return "the paragraph cites none of the facts it was given", cited
    bad = _FORBIDDEN.search(paragraph)
    if bad:
        return f"the paragraph makes a claim the app never lets AI make ({bad.group(0)!r}: compatibility, " \
               "safety or a guarantee)", cited
    allowed = {_norm(n) for f in cited for n in _numbers(f"{f.label} {f.value}")}
    for n in _numbers(paragraph):
        if _norm(n) not in allowed:
            return f"the number {n} is not in a cited fact", cited
    return None, cited


def summarize(llm: Optional[LLMClient], facts: Sequence[Fact], *, scope: str) -> SummaryResult:
    if llm is None:
        return SummaryResult(ai_status="not_configured", message="No AI provider is configured.")
    facts = list(facts)[:MAX_FACTS]
    try:
        resp = llm.complete([Message(role="user", text=_prompt(facts, scope))], system=SYSTEM_PROMPT,
                            max_tokens=MAX_TOKENS, temperature=0.0)
    except Exception as exc:  # noqa: BLE001 - provider outage degrades the summary, never the roadmap
        log.warning("roadmap_summary_call_failed", extra={"error_class": type(exc).__name__})
        return SummaryResult(ai_status="failed", message="The AI did not answer; try again.")
    data = _parse(resp.text)
    if data is None or not isinstance(data.get("paragraph"), str) or not isinstance(data.get("cites", []), list):
        return SummaryResult(ai_status="failed", message="The AI reply was not readable.", model=resp.model,
                             usage=resp.usage)
    paragraph = " ".join(data["paragraph"].split())
    reason, cited = check(paragraph, [str(c) for c in data.get("cites", [])], facts)
    if reason:
        return SummaryResult(ai_status="failed", message=f"Summary dropped: {reason}.", model=resp.model,
                             usage=resp.usage)
    return SummaryResult(text=paragraph, cites=cited, ai_status="ok", model=resp.model, usage=resp.usage)


__all__ = ["FEATURE", "LABEL", "MAX_FACTS", "SYSTEM_PROMPT", "AiStatus", "Fact", "SummaryResult", "check", "summarize"]
