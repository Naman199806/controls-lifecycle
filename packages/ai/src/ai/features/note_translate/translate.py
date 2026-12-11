"""Translate operator notes and label a group of them, for display only.

Two bounded calls, each replying with JSON:

* ``translate``: notes with ids ([N1], [N2], ...) -> {"translations": [{"id": str, "text": str}]}.
* ``label_group``: the notes of one problem the fixed rules grouped -> {"label": str}, a few plain words.

Fixed post-checks (``check``) on every text the model writes:

* not empty, at most ``MAX_TEXT`` characters;
* every number in it appears in the source note(s) (no invented counts, lines or minutes);
* no ranking, priority, minutes, cost or safety/compatibility words (``_FORBIDDEN``): the order and the minutes
  come from rules.improvement_plan, and AI never says a part is compatible or safe.

A translation that fails is dropped alone (the note is shown as written); a label that fails is dropped. The
grouping, ranking and every number stay as the rules computed them, with or without AI.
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

FEATURE = "note_translate"
LABEL = "AI translation · display only · the rules group, rank and count"
MAX_NOTES = 50
MAX_NOTE_CHARS = 300
MAX_TEXT = 300
MAX_LABEL = 80
MAX_TOKENS = 2000

AiStatus = Literal["ok", "not_configured", "failed"]

SYSTEM_PROMPT_TRANSLATE = """You translate short notes that machine operators typed into a plant's stop log.
Translate each note into plain English, keeping its meaning, its numbers and any names or codes exactly as written.
Use the vocabulary of the plant floor (conveyor, rack, transfer car, pusher, chain, sensor). Do not add causes,
advice, rankings, durations or numbers that are not in the note. Never say a part is compatible or safe.
Reply with one JSON object and nothing else: {"translations": [{"id": str, "text": str}]}
"""

SYSTEM_PROMPT_LABEL = """You name one problem on a production line from the operator notes that fixed rules have
already grouped together. Reply with a short plain-English name of 3 to 10 words that says what fails and where,
for example "dryer exit transfer car slipping, lines 5 and 6". Use only numbers that appear in the notes. Do not
rank, prioritise, give durations, costs or counts, and never say a part is compatible or safe.
Reply with one JSON object and nothing else: {"label": str}
"""

_NUM = re.compile(r"\d+(?:\.\d+)?")           # a comma separates numbers ("5,6"), it is not a decimal point
_FORBIDDEN = re.compile(
    r"\b(minutes?|mins?|priority|prioriti[sz]\w*|rank\w*|most important|biggest|worst|cost\w*|dollars?|euros?|"
    r"compatib\w*|equivalent|safe to install|drop[- ]in replacement|guarantee\w*)\b", re.I)


@dataclass(frozen=True)
class Translation:
    note: str
    text: Optional[str]                 # None: dropped by a check, show the note as written
    message: Optional[str] = None


@dataclass(frozen=True)
class TranslateResult:
    translations: tuple[Translation, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    label: str = LABEL


@dataclass(frozen=True)
class LabelResult:
    text: Optional[str] = None
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    label: str = LABEL


def _numbers(text: str) -> set[str]:
    return {f"{float(n):g}" for n in _NUM.findall(text)}


def check(text: str, sources: Sequence[str], *, limit: int = MAX_TEXT) -> Optional[str]:
    """The reason a text the model wrote fails, or None. Pure: the fixed post-check."""
    t = " ".join((text or "").split())
    if not t:
        return "empty text"
    if len(t) > limit:
        return f"longer than {limit} characters"
    bad = _FORBIDDEN.search(t)
    if bad:
        return f"it says {bad.group(0)!r}: ranking, minutes, cost and safety come from the rules, not from AI"
    allowed = set().union(*(_numbers(s) for s in sources)) if sources else set()
    extra = sorted(_numbers(t) - allowed)
    if extra:
        return f"the number {extra[0]} is not in the note"
    return None


def _parse(text: str) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(strip_code_fences(text))
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _clean(notes: Sequence[str]) -> list[str]:
    out: list[str] = []
    for n in notes:
        n = " ".join(str(n).split())[:MAX_NOTE_CHARS]
        if n and n not in out:
            out.append(n)
    return out[:MAX_NOTES]


def translate(llm: Optional[LLMClient], notes: Sequence[str], *, language: str = "Greek") -> TranslateResult:
    """Translate up to MAX_NOTES distinct notes. Order and spelling of the notes are kept."""
    if llm is None:
        return TranslateResult(ai_status="not_configured", message="No AI provider is configured.")
    clean = _clean(notes)
    if not clean:
        return TranslateResult()
    ids = {f"N{i}": n for i, n in enumerate(clean, start=1)}
    prompt = "\n".join([f"Notes, written in {language} (some mix in English or codes):",
                        *(f"[{k}] {v}" for k, v in ids.items())])
    try:
        resp = llm.complete([Message(role="user", text=prompt)], system=SYSTEM_PROMPT_TRANSLATE,
                            max_tokens=MAX_TOKENS, temperature=0.0)
    except Exception as exc:  # noqa: BLE001 - a provider outage leaves the notes as written
        log.warning("note_translate_call_failed", extra={"error_class": type(exc).__name__})
        return TranslateResult(ai_status="failed", message="The AI did not answer; notes are shown as written.")
    data = _parse(resp.text)
    rows = data.get("translations") if data else None
    if not isinstance(rows, list):
        return TranslateResult(ai_status="failed", message="The AI reply was not readable.", model=resp.model,
                               usage=resp.usage)
    got: dict[str, str] = {}
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("text"), str):
            got.setdefault(r["id"], " ".join(r["text"].split()))
    out = []
    for k, note in ids.items():
        text = got.get(k)
        if text is None:
            out.append(Translation(note, None, "no translation returned"))
            continue
        reason = check(text, [note])
        out.append(Translation(note, None if reason else text, f"dropped: {reason}" if reason else None))
    return TranslateResult(tuple(out), "ok", None, resp.model, resp.usage)


def label_group(llm: Optional[LLMClient], notes: Sequence[str], *, where: str = "") -> LabelResult:
    """A plain-English name for one group of notes the rules already formed."""
    if llm is None:
        return LabelResult(ai_status="not_configured", message="No AI provider is configured.")
    clean = _clean(notes)
    if not clean:
        return LabelResult(ai_status="failed", message="No notes to name.")
    prompt = "\n".join([f"Location: {where}" if where else "Location: not given", "Notes in this group:",
                        *(f"- {n}" for n in clean)])
    try:
        resp = llm.complete([Message(role="user", text=prompt)], system=SYSTEM_PROMPT_LABEL, max_tokens=200,
                            temperature=0.0)
    except Exception as exc:  # noqa: BLE001
        log.warning("note_label_call_failed", extra={"error_class": type(exc).__name__})
        return LabelResult(ai_status="failed", message="The AI did not answer; the rules' label is shown.")
    data = _parse(resp.text)
    text = data.get("label") if data else None
    if not isinstance(text, str):
        return LabelResult(ai_status="failed", message="The AI reply was not readable.", model=resp.model,
                           usage=resp.usage)
    text = " ".join(text.split())
    reason = check(text, [*clean, where], limit=MAX_LABEL)
    if reason:
        return LabelResult(ai_status="failed", message=f"Label dropped: {reason}.", model=resp.model,
                           usage=resp.usage)
    return LabelResult(text=text, model=resp.model, usage=resp.usage)


__all__ = ["FEATURE", "LABEL", "MAX_NOTES", "SYSTEM_PROMPT_LABEL", "SYSTEM_PROMPT_TRANSLATE", "AiStatus",
           "LabelResult", "Translation", "TranslateResult", "check", "label_group", "translate"]
