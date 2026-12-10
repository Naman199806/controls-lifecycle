"""PM audit summary (brief 156): at most two sentences over the line's PM-audit table, citing the flags it uses.

The flags come from rules.pm_audit; the model never decides one. One bounded call; the model replies with JSON
{"summary": str, "cites": [flag ids]}. Fixed post-checks keep the summary only when:

* it has one or two sentences and cites at least one flag, and only ids it was given;
* every number it writes appears in a flag it cites;
* it never says a part or a change is compatible or safe to install, and never promises an outcome.

Otherwise it is dropped whole (status "failed" with the reason); the table stays as the rules made it.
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

FEATURE = "pm_audit_summary"
LABEL = "AI suggestion · needs review · cites the rule flags"
MAX_FLAGS = 40
MAX_CHARS = 600
MAX_SENTENCES = 2
MAX_TOKENS = 300

AiStatus = Literal["ok", "not_configured", "failed", "no_flags"]

SYSTEM_PROMPT = """You summarise a preventive-maintenance audit of one production line for its maintenance lead.
You are given flags, each with an id in brackets like [F3]. Fixed rules raised them from the plant's PM work orders,
stops and manuals; you never add, remove or judge a flag.
Write AT MOST TWO plain sentences: which machines need attention first and why, citing the flag ids inline like [F1].
Use only numbers that appear in the flags you cite, written as given. Never say a part or a change is compatible,
equivalent or safe to install, and never promise results.
Reply with one JSON object and nothing else: {"summary": str, "cites": [str]}
"""

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_FORBIDDEN = re.compile(r"\b(compatib\w*|equivalent|safe to install|safe|guarantee\w*)\b", re.I)
_SENTENCE_END = re.compile(r"[.!?](?:\s|$)")
_INLINE_ID = re.compile(r"\[(F\d+)\]")


@dataclass(frozen=True)
class FlagFact:
    id: str
    machine: str
    rule: str
    text: str


@dataclass(frozen=True)
class SummaryResult:
    text: Optional[str] = None
    cites: tuple[FlagFact, ...] = ()
    ai_status: AiStatus = "ok"
    message: Optional[str] = None
    model: Optional[str] = None
    usage: Usage = field(default_factory=Usage)


def _numbers(text: str) -> list[str]:
    return [m.group(0).rstrip(",.").replace(",", "") for m in _NUM.finditer(text)]


def _prompt(flags: Sequence[FlagFact], line: str) -> str:
    return "\n".join([f"Line: {line}", "Flags:"] + [f"[{f.id}] {f.machine} · {f.rule}: {f.text}" for f in flags])


def check(summary: str, cite_ids: Sequence[str], flags: Sequence[FlagFact]) -> tuple[Optional[str], tuple[FlagFact, ...]]:
    """(reason it fails or None, the cited flags). Pure: the fixed post-check."""
    by_id = {f.id: f for f in flags}
    ids = list(dict.fromkeys([*cite_ids, *_INLINE_ID.findall(summary)]))
    unknown = [i for i in ids if i not in by_id]
    cited = tuple(by_id[i] for i in ids if i in by_id)
    if not summary.strip():
        return "empty summary", cited
    if len(summary) > MAX_CHARS:
        return f"longer than {MAX_CHARS} characters", cited
    if unknown:
        return f"it cites flags that do not exist ({', '.join(unknown)})", cited
    if not cited:
        return "it cites none of the flags", cited
    if len(_SENTENCE_END.findall(summary.strip())) > MAX_SENTENCES:
        return f"more than {MAX_SENTENCES} sentences", cited
    bad = _FORBIDDEN.search(summary)
    if bad:
        return f"it makes a claim the app never lets AI make ({bad.group(0)!r})", cited
    allowed = {n for f in cited for n in _numbers(f"{f.machine} {f.rule} {f.text}")}
    for n in _numbers(_INLINE_ID.sub("", summary)):
        if n not in allowed:
            return f"the number {n} is not in a cited flag", cited
    return None, cited


def _parse(text: str) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(strip_code_fences(text))
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def summarize(llm: Optional[LLMClient], flags: Sequence[FlagFact], *, line: str) -> SummaryResult:
    if llm is None:
        return SummaryResult(ai_status="not_configured", message="No AI provider is configured.")
    flags = list(flags)[:MAX_FLAGS]
    if not flags:
        return SummaryResult(ai_status="no_flags", message="No flags to summarise.")
    try:
        resp = llm.complete([Message(role="user", text=_prompt(flags, line))], system=SYSTEM_PROMPT,
                            max_tokens=MAX_TOKENS, temperature=0.0)
    except Exception as exc:  # noqa: BLE001 - a provider outage drops the summary, never the audit
        log.warning("pm_audit_summary_call_failed", extra={"error_class": type(exc).__name__})
        return SummaryResult(ai_status="failed", message="The AI did not answer; try again.")
    data = _parse(resp.text)
    if data is None or not isinstance(data.get("summary"), str) or not isinstance(data.get("cites", []), list):
        return SummaryResult(ai_status="failed", message="The AI reply was not readable.", model=resp.model,
                             usage=resp.usage)
    text = " ".join(data["summary"].split())
    reason, cited = check(text, [str(c) for c in data.get("cites", [])], flags)
    if reason:
        return SummaryResult(ai_status="failed", message=f"Summary dropped: {reason}.", model=resp.model,
                             usage=resp.usage)
    return SummaryResult(text=text, cites=cited, ai_status="ok", model=resp.model, usage=resp.usage)


__all__ = ["FEATURE", "LABEL", "SYSTEM_PROMPT", "AiStatus", "FlagFact", "SummaryResult", "check", "summarize"]
