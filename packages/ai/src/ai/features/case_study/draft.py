"""Reference story wording (brief 119): a one-page story drafted from a pilot's CONFIRMED results only.

One bounded call. The model sees the confirmed facts (each with an id like [F2]; goals as [G1]) and replies with
JSON {"title", "problem", "found", "cites"}. It never sees the plant's or the company's name. Fixed post-checks
decide whether the draft is kept:

* it cites only ids it was given, and at least one confirmed pilot result or success criterion;
* every number in the title, problem and found appears in a fact it cites (no invented, computed or uncited number);
* no quotation: quotes come only from the plant, in its own words, never from the AI;
* no company or plant name it was told to avoid, and never "compatible", "safe to install" or a guarantee.

A draft that fails a check is dropped whole; the caller falls back to ``fallback()``, a plain fixed-template draft
from the same facts. The plant edits and approves the story; the AI only words it.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

from ai.core.llm import LLMClient, Message, Usage
from ai.core.structured import strip_code_fences

log = logging.getLogger(__name__)

FEATURE = "case_study"
LABEL = "AI draft · worded from confirmed pilot results only · the plant edits and approves"
MAX_FACTS = 30
MAX_TITLE, MAX_PROBLEM, MAX_FOUND = 160, 1500, 2500
MAX_TOKENS = 900
CONFIRMED_SOURCES = ("pilot_result", "pilot_criteria")

AiStatus = Literal["ok", "not_configured", "failed"]

SYSTEM_PROMPT = """You draft a one-page reference story about a 30-day pilot of Racklore, a read-only tool for plant
maintenance and controls teams, for other plant managers to read. You are given facts, each with an id in brackets
like [F2]; every fact was confirmed by a person at the plant. [G..] facts are the goals agreed at the start.
Write:
- "title": one short line, at most 12 words.
- "problem": 1 to 3 plain sentences: what the plant wanted to fix, from the goals.
- "found": 2 to 5 plain sentences: what Racklore found and what the plant confirmed, with the numbers.
Use only numbers that appear in the facts, written as given, and list the ids of every fact you used in "cites".
Do not compute new numbers (no sums, percentages, differences or money that is not in a fact).
Never write a quote or put words in anyone's mouth; quotes come only from the plant. Do not name the company, the
plant, a person or a place. Never say a part is compatible, equivalent or safe to install, and never promise results.
Reply with one JSON object and nothing else: {"title": str, "problem": str, "found": str, "cites": [str]}
"""

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_QUOTES = re.compile("[\"“”«»„]")
_FORBIDDEN = re.compile(r"\b(compatib\w*|equivalent|safe to install|drop[- ]in replacement|guarantee\w*)\b", re.I)


@dataclass(frozen=True)
class Fact:
    id: str
    label: str
    value: str
    source: str = ""


@dataclass(frozen=True)
class StoryDraft:
    title: Optional[str] = None
    problem: Optional[str] = None
    found: Optional[str] = None
    cites: tuple[Fact, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)


def _fmt(v: Any) -> str:
    f = float(v)
    return str(int(f)) if f.is_integer() else f"{f:g}"


def facts_from_metrics(metrics: Iterable[Mapping[str, Any]], goals: Sequence[str] = ()) -> list[Fact]:
    """Facts for the prompt from a story's metrics (store.references.build_metrics) and the pilot's goals."""
    out: list[Fact] = []
    for i, m in enumerate(list(metrics)[:MAX_FACTS], start=1):
        value = _fmt(m.get("value", 0)) + (f" {m['unit']}" if m.get("unit") else "")
        if m.get("target") is not None:
            value += f" (target {_fmt(m['target'])}, {'met' if m.get('met') else 'not met'})"
        out.append(Fact(f"F{i}", str(m.get("label", "")).strip(), value, str(m.get("source", ""))))
    for i, g in enumerate([g for g in goals if str(g).strip()][:10], start=1):
        out.append(Fact(f"G{i}", f"Goal agreed at the start: {str(g).strip()}", "", "goal"))
    return out


def _norm(n: str) -> str:
    n = n.replace(",", "")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n


def _numbers(text: str) -> list[str]:
    return [m.group(0).rstrip(",.") for m in _NUM.finditer(text)]


def _prompt(facts: Sequence[Fact]) -> str:
    lines = ["Pilot of one line. Facts:"]
    lines += [f"[{f.id}] {f.label}" + (f": {f.value}" if f.value else "") for f in facts]
    return "\n".join(lines)


def check(title: str, problem: str, found: str, cite_ids: Sequence[str], facts: Sequence[Fact], *,
          forbidden_names: Sequence[str] = ()) -> tuple[Optional[str], tuple[Fact, ...]]:
    """(reason it fails or None, the cited facts). Pure: the fixed post-check."""
    by_id = {f.id: f for f in facts}
    cited = tuple(by_id[c] for c in dict.fromkeys(cite_ids) if c in by_id)
    parts = {"title": (title, MAX_TITLE), "problem": (problem, MAX_PROBLEM), "found": (found, MAX_FOUND)}
    if not title.strip() or not found.strip():
        return "the title or what was found is empty", cited
    for name, (text, limit) in parts.items():
        if len(text) > limit:
            return f"the {name} is longer than {limit} characters", cited
    if not any(f.source.split(":")[0] in CONFIRMED_SOURCES for f in cited):
        return "the draft cites no confirmed result", cited
    whole = " ".join(t for t, _ in parts.values())
    if _QUOTES.search(whole):
        return "the draft contains a quotation; quotes come only from the plant", cited
    bad = _FORBIDDEN.search(whole)
    if bad:
        return f"the draft makes a claim the app never lets AI make ({bad.group(0)!r})", cited
    low = whole.lower()
    for n in forbidden_names:
        if n and n.strip() and n.strip().lower() in low:
            return "the draft uses a name the plant has not approved", cited
    allowed = {_norm(n) for f in cited for n in _numbers(f"{f.label} {f.value}")}
    for n in _numbers(whole):
        if _norm(n) not in allowed:
            return f"the number {n} is not in a cited confirmed fact", cited
    return None, cited


def _parse(text: str) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(strip_code_fences(text))
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _clean(v: Any) -> str:
    return " ".join(v.split()) if isinstance(v, str) else ""


def draft(llm: Optional[LLMClient], facts: Sequence[Fact], *, forbidden_names: Sequence[str] = ()) -> StoryDraft:
    """Word a story from confirmed facts. Never raises: a provider outage or a failed check returns status failed."""
    if llm is None:
        return StoryDraft(ai_status="not_configured", message="No AI provider is configured.")
    facts = list(facts)[:MAX_FACTS + 10]
    try:
        resp = llm.complete([Message(role="user", text=_prompt(facts))], system=SYSTEM_PROMPT,
                            max_tokens=MAX_TOKENS, temperature=0.0)
    except Exception as exc:  # noqa: BLE001 - an outage degrades the wording, never the story's facts
        log.warning("case_study_call_failed", extra={"error_class": type(exc).__name__})
        return StoryDraft(ai_status="failed", message="The AI did not answer; try again.")
    data = _parse(resp.text)
    if data is None or not isinstance(data.get("cites", []), list):
        return StoryDraft(ai_status="failed", message="The AI reply was not readable.", model=resp.model,
                          usage=resp.usage)
    title, problem, found = _clean(data.get("title")), _clean(data.get("problem")), _clean(data.get("found"))
    reason, cited = check(title, problem, found, [str(c) for c in data.get("cites", [])], facts,
                          forbidden_names=forbidden_names)
    if reason:
        return StoryDraft(ai_status="failed", message=f"Draft dropped: {reason}.", model=resp.model, usage=resp.usage)
    return StoryDraft(title=title, problem=problem, found=found, cites=cited, model=resp.model, usage=resp.usage)


def fallback(facts: Sequence[Fact]) -> StoryDraft:
    """A plain draft from the same facts with fixed templates (no AI): used when the AI is off or its draft failed."""
    days = next((f for f in facts if f.source.startswith("plan:")), None)
    title = f"What a {days.value.split()[0]}-day pilot found on one line" if days else "What a pilot found on one line"
    goals = [f.label.split(": ", 1)[-1] for f in facts if f.source == "goal"]
    problem = ("Goals agreed at the start: " + "; ".join(goals) + ".") if goals else ""
    found = "Confirmed results: " + "; ".join(
        f"{f.label}: {f.value}" for f in facts if f.source.split(":")[0] in CONFIRMED_SOURCES) + "."
    return StoryDraft(title=title, problem=problem, found=found, cites=tuple(facts), ai_status="ok", model=None)


__all__ = ["CONFIRMED_SOURCES", "FEATURE", "LABEL", "MAX_FACTS", "SYSTEM_PROMPT", "AiStatus", "Fact", "StoryDraft",
           "check", "draft", "facts_from_metrics", "fallback"]
