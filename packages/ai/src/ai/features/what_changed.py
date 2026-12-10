"""Reword the "what changed this week" card (brief 157). AI phrases; the rule decides.

The input is ``rules.what_changed.WhatChangedResult``: the changes that passed the fixed threshold and the drivers
found in the records. The model only rewrites the card in plain words for a plant manager. Fixed checks around it:

* the model sees the computed changes and drivers only, never raw stops or files;
* every number in its text must be one the facts give (minutes, percentages, counts, dates, rung numbers), and
  every record it cites must be a driver's ref; otherwise the card is the rule's own text;
* sentences that suggest acting on the PLC, or that call a part compatible or safe to install, are removed;
* nothing to say (no change, or no driver) means no model call: the rule's text is the card.
"""
from __future__ import annotations

import json
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field
from rules.what_changed import WhatChangedResult

from ai.core.llm import LLMClient, Message
from ai.core.structured import StructuredOutputError, complete_json

FEATURE = "what_changed_card"
AI_LABEL = "AI suggestion · needs review"
RULE_LABEL = "Rule result"
MAX_TOKENS = 400
MAX_TEXT = 320
MAX_CHANGES_IN_PROMPT = 8

SYSTEM_PROMPT = (
    "You rewrite one short card for a plant manager: what changed on a production line this week and the records "
    "that explain it. You get the changes a fixed rule computed and the drivers it found in the records (fault "
    "codes, PLC program changes, part swaps, new shifts or products), each with its date and id. Write one or two "
    "plain sentences, most important first. Use only the numbers, dates, machines, fault codes, rung numbers and "
    "names in the facts; do not compute new numbers. Say a driver came before the change, not that it caused it. "
    "Never suggest editing, reverting or downloading a PLC program, going online, forcing or bypassing anything, "
    "and never say a part is compatible or safe to install. Return JSON: {\"text\": ..., \"cites\": [driver ids]}."
)

_UNSAFE = re.compile(
    r"\b(?:forc(?:e|ed|es|ing)\b|bypass\w*|jumper\w*|overrid\w*|go(?:ing)?\s+online|online[\s-]+edit\w*|"
    r"download\w*|revert\w*|roll(?:ing)?\s+(?:it\s+)?back|compatible|safe\s+to\s+install|"
    r"(?:you|we|they)\s+(?:should|must|need\s+to)\s+(?:\w+\s+)?(?:change|edit|set|modify|adjust|undo))",
    re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


class _Draft(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    cites: list[str] = Field(default_factory=list, max_length=20)


class WhatChangedPhrase(BaseModel):
    label: str
    ai_status: Literal["ok", "not_configured", "invalid_output", "nothing_to_phrase"]
    text: str
    rule_text: str = Field(description="The rule's own card, always kept next to the AI wording")
    cites: list[str] = Field(default_factory=list)
    dropped: int = 0
    model: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text or "")}


def facts(r: WhatChangedResult) -> dict:
    """Exactly what the model sees: the computed changes and drivers, no raw records."""
    return {
        "line": r.line, "week": f"{r.week.start.isoformat()} to {r.week.end.isoformat()}",
        "card": r.card.text,
        "changes": [{
            "headline": c.headline, "before": c.before, "after": c.after, "pct": c.pct, "unit": c.unit,
            "why_counted": c.why_counted,
            "drivers": [{"id": d.ref, "kind": d.kind, "date": d.day.isoformat(), "text": d.text, "machine": d.machine,
                         "fault_code": d.fault_code, "rungs": d.rungs, "by": d.by, "part": d.part}
                        for d in c.drivers],
        } for c in r.changes[:MAX_CHANGES_IN_PROMPT]],
    }


def _allowed_numbers(f: dict) -> set[str]:
    out = _numbers(json.dumps(f, default=str))
    for c in f["changes"]:
        for v in (c["before"], c["after"], c["pct"]):
            if v is None:
                continue
            out.add(f"{abs(v):.0f}")
            out.add(f"{abs(v):g}")
        for d in c["drivers"]:
            y, m, day = d["date"].split("-")
            out.update({str(int(day)), str(int(m)), y})
    return out


def _rule(r: WhatChangedResult, status: str, *, dropped: int = 0, model: Optional[str] = None,
          tokens: tuple[int, int] = (0, 0)) -> WhatChangedPhrase:
    return WhatChangedPhrase(label=RULE_LABEL, ai_status=status, text=r.card.text,  # type: ignore[arg-type]
                             rule_text=r.card.text, cites=list(r.card.driver_refs), dropped=dropped, model=model,
                             input_tokens=tokens[0], output_tokens=tokens[1])


def phrase_card(llm: Optional[LLMClient], r: WhatChangedResult) -> WhatChangedPhrase:
    """The card in plain words, or the rule's own text. Never raises for model trouble."""
    headline = next((c for c in r.changes if c.key == r.card.change_key), None)
    if headline is None or not headline.drivers:
        return _rule(r, "nothing_to_phrase")
    if llm is None:
        return _rule(r, "not_configured")
    f = facts(r)
    try:
        draft, resp = complete_json(llm, [Message(role="user", text="Facts:\n" + json.dumps(f, default=str, indent=1))],
                                    _Draft, system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS)
    except StructuredOutputError as exc:
        return _rule(r, "invalid_output", tokens=(sum(x.usage.input_tokens for x in exc.responses),
                                                  sum(x.usage.output_tokens for x in exc.responses)))
    tokens = (resp.usage.input_tokens, resp.usage.output_tokens)
    kept, dropped = [], 0
    for s in _SENTENCE.split(draft.text.strip()):
        if not s:
            continue
        if _UNSAFE.search(s):
            dropped += 1
        else:
            kept.append(s)
    text = " ".join(kept).strip()
    refs = {d.ref for c in r.changes for d in c.drivers}
    cites = [c for c in dict.fromkeys(x.strip() for x in draft.cites) if c]
    if (not text or len(text) > MAX_TEXT or not _numbers(text) <= _allowed_numbers(f)
            or any(c not in refs for c in cites)):
        return _rule(r, "invalid_output", dropped=dropped, model=resp.model or None, tokens=tokens)
    return WhatChangedPhrase(label=AI_LABEL, ai_status="ok", text=text, rule_text=r.card.text,
                             cites=cites or list(r.card.driver_refs), dropped=dropped, model=resp.model or None,
                             input_tokens=tokens[0], output_tokens=tokens[1])


__all__ = ["AI_LABEL", "FEATURE", "RULE_LABEL", "SYSTEM_PROMPT", "WhatChangedPhrase", "facts", "phrase_card"]
