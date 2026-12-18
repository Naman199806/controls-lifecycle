"""Phrase "explain this number" (brief 262). The numbers come from fixed rules; the model only words them.

The input is the explanation the web app already computed: the formula (with its cited definition), the inputs, the
period, the data status and the top contributors by minutes. The model rewrites it in two or three plain sentences.
Fixed checks around it:

* the model sees those facts only, never raw stops or files;
* every number in its text must be one the facts give; otherwise the rule's own text is used;
* sentences that suggest acting on the PLC, or that call a part compatible or safe to install, are removed;
* no model, a bad answer or nothing to say means the rule's text, always kept next to the AI wording.
"""
from __future__ import annotations

import json
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from ai.core.llm import LLMClient, Message
from ai.core.structured import StructuredOutputError, complete_json

FEATURE = "explain_number"
AI_LABEL = "AI wording · numbers from rules"
RULE_LABEL = "Rule result"
MAX_TOKENS = 350
MAX_TEXT = 420

SYSTEM_PROMPT = (
    "You explain one KPI number to a controls engineer who does not trust it yet. You get the formula and its cited "
    "definition, the inputs for this period, the data status and the biggest contributors by minutes, all computed by "
    "fixed rules. Write two or three plain sentences: what the number is, what it is made of, what moved it most. Use "
    "only numbers, names and dates that are in the facts; do not compute new numbers or percentages. Never suggest "
    "editing a PLC program, forcing or bypassing anything, and never say a part is compatible or safe to install. "
    "Return JSON: {\"text\": ...}."
)

_UNSAFE = re.compile(
    r"\b(?:forc(?:e|ed|es|ing)\b|bypass\w*|jumper\w*|overrid\w*|go(?:ing)?\s+online|online[\s-]+edit\w*|"
    r"download\w*|revert\w*|roll(?:ing)?\s+(?:it\s+)?back|compatible|safe\s+to\s+install|"
    r"(?:you|we|they)\s+(?:should|must|need\s+to)\s+(?:\w+\s+)?(?:change|edit|set|modify|adjust|undo))",
    re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


class Contributor(BaseModel):
    label: str
    minutes: float
    share_pct: float


class NumberFacts(BaseModel):
    """Everything the model may use. Built by the web app's rules from the same data the popover shows."""
    kpi: str
    name: str
    value_text: str
    period: str
    owner: Optional[str] = None
    formula: str
    source: str
    inputs: list[str] = Field(default_factory=list)
    data_status: str = ""
    contributors: list[Contributor] = Field(default_factory=list, max_length=3)
    rule_text: str = Field(min_length=1, description="The rule's own explanation, used when the model is not")


class _Draft(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class NumberPhrase(BaseModel):
    label: str
    ai_status: Literal["ok", "not_configured", "invalid_output"]
    text: str
    rule_text: str
    dropped: int = 0
    model: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text or "")}


def _allowed(f: NumberFacts) -> set[str]:
    out = _numbers(json.dumps(f.model_dump(exclude={"rule_text"}), default=str))
    for c in f.contributors:
        for v in (c.minutes, c.share_pct):
            out.update({f"{abs(v):.0f}", f"{abs(v):g}", f"{abs(v):.1f}"})
    return out


def _rule(f: NumberFacts, status: str, *, dropped: int = 0, model: Optional[str] = None,
          tokens: tuple[int, int] = (0, 0)) -> NumberPhrase:
    return NumberPhrase(label=RULE_LABEL, ai_status=status, text=f.rule_text, rule_text=f.rule_text,  # type: ignore[arg-type]
                        dropped=dropped, model=model, input_tokens=tokens[0], output_tokens=tokens[1])


def phrase_explanation(llm: Optional[LLMClient], f: NumberFacts) -> NumberPhrase:
    """The explanation in plain words, or the rule's own text. Never raises for model trouble."""
    if llm is None:
        return _rule(f, "not_configured")
    shown = f.model_dump(exclude={"rule_text"})
    try:
        draft, resp = complete_json(llm, [Message(role="user", text="Facts:\n" + json.dumps(shown, indent=1))],
                                    _Draft, system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS)
    except StructuredOutputError as exc:
        return _rule(f, "invalid_output", tokens=(sum(x.usage.input_tokens for x in exc.responses),
                                                  sum(x.usage.output_tokens for x in exc.responses)))
    tokens = (resp.usage.input_tokens, resp.usage.output_tokens)
    kept = [s for s in _SENTENCE.split(draft.text.strip()) if s and not _UNSAFE.search(s)]
    dropped = len([s for s in _SENTENCE.split(draft.text.strip()) if s]) - len(kept)
    text = " ".join(kept).strip()
    if not text or len(text) > MAX_TEXT or not _numbers(text) <= _allowed(f):
        return _rule(f, "invalid_output", dropped=dropped, model=resp.model or None, tokens=tokens)
    return NumberPhrase(label=AI_LABEL, ai_status="ok", text=text, rule_text=f.rule_text, dropped=dropped,
                        model=resp.model or None, input_tokens=tokens[0], output_tokens=tokens[1])


__all__ = ["AI_LABEL", "Contributor", "FEATURE", "NumberFacts", "NumberPhrase", "RULE_LABEL", "SYSTEM_PROMPT",
           "phrase_explanation"]
