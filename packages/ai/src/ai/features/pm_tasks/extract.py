"""Suggested PM tasks from an OEM manual's maintenance schedule, each citing the page and line it was read from.

A deterministic pre-filter keeps only lines that state an interval ("every 500 h", "monthly", "each shift"),
so the model reads little. Post-checks keep a suggestion only when its quote is found on the cited page and
the interval it states is in that quote; the kept quote is the exact extracted line, not the model's copy.
Hours stay operating hours (no guessed shift pattern); months are 30 days, years 365, stated as assumptions.

AI proposes; a person accepts or rejects each task in the review queue. Nothing here says a part is
compatible or safe to install.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional, Sequence

from parser.documents import PdfPage, collapse

from ai.core.llm import LLMClient, Message

FEATURE = "pm_tasks"
AI_LABEL = "AI suggestion from the manual · needs review"
MAX_LINES_PER_CALL = 120
MAX_CALLS = 4
MAX_LINE_CHARS = 300
MAX_TOKENS = 2048
AI_CONFIDENCE_CAP = 0.9
TASK_KINDS = ("inspection", "lubrication", "cleaning", "adjustment", "calibration", "condition_check",
              "replacement", "overhaul", "other")
UNITS = ("hours", "days", "weeks", "months", "years", "shifts")
UNIT_DAYS = {"days": 1, "weeks": 7, "months": 30, "years": 365}
WORD_INTERVALS = {"daily": ("days", 1), "weekly": ("weeks", 1), "monthly": ("months", 1),
                  "quarterly": ("months", 3), "annually": ("years", 1), "yearly": ("years", 1)}
ASSUMPTIONS = ("A month is taken as 30 days and a year as 365.",
               "Operating-hour intervals stay in hours; set the calendar interval from your shift pattern.")
_INTERVAL_RE = re.compile(
    r"\b(every|each|after|daily|weekly|monthly|quarterly|annually|yearly|interval)\b|\d+\s*(h|hrs?|hours?|"
    r"days?|weeks?|months?|years?|shifts?|op\.?\s*h)\b", re.IGNORECASE)
_BANNED = re.compile(r"\b(compatible|compatibility|safe to install|drop-in replacement)\b", re.IGNORECASE)

SYSTEM_PROMPT = """You read lines from the maintenance schedule of an industrial machine's OEM manual and \
list the preventive maintenance tasks they state.

Rules:
- Use only the lines given. Each line starts with its location, like [p12 L7]: page 12, line 7.
- Propose a task only when a line states both the work and how often (an interval).
- "quote" must be copied character for character from that one line (without the [p L] prefix).
- interval_value is the number the line states (1 for "monthly", "daily" and the like); interval_unit is one \
of hours, days, weeks, months, years, shifts. Never convert units and never guess an interval.
- kind is one of inspection, lubrication, cleaning, adjustment, calibration, condition_check, replacement, \
overhaul, other.
- Do NOT say whether a part is compatible, a valid replacement, or safe to install.
- Reply with one JSON object and nothing else: {"tasks": [{"page": int, "line": int, "quote": str, \
"title": str, "kind": str, "interval_value": number, "interval_unit": str, "failure_mode": str or null, \
"confidence": number 0..1}]}. Use {"tasks": []} when no line states a task.
"""


@dataclass(frozen=True)
class CandidateLine:
    page: int
    line: int
    text: str


@dataclass(frozen=True)
class PmTaskSuggestion:
    title: str
    kind: str
    interval_value: float
    interval_unit: str
    interval_days: Optional[int]       # calendar units only
    interval_hours: Optional[int]      # operating hours only
    failure_mode: Optional[str]
    page: int
    line: int
    quote: str                         # the exact extracted line (verified)
    confidence: float
    origin: str = "ai"
    label: str = AI_LABEL


@dataclass(frozen=True)
class DroppedSuggestion:
    reason: str
    page: Optional[int] = None
    title: Optional[str] = None


@dataclass
class PmTaskSuggestions:
    suggestions: list[PmTaskSuggestion] = field(default_factory=list)
    dropped: list[DroppedSuggestion] = field(default_factory=list)
    calls: int = 0
    failed_chunks: int = 0
    skipped_lines: int = 0
    model: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0
    assumptions: tuple[str, ...] = ASSUMPTIONS


def candidate_lines(pages: Sequence[PdfPage]) -> list[CandidateLine]:
    """Lines that state an interval: the only ones the model sees."""
    out = []
    for p in pages:
        for i, text in enumerate(p.lines, start=1):
            if text.strip() and _INTERVAL_RE.search(text):
                out.append(CandidateLine(p.number, i, text))
    return out


def _parse(text: str) -> Optional[list[dict]]:
    s = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        return None
    return [t for t in data["tasks"] if isinstance(t, dict)]


def _locate(page: PdfPage, line_no: object, quote: str) -> Optional[int]:
    q = collapse(quote)
    if len(q) < 4:
        return None
    if isinstance(line_no, int) and 1 <= line_no <= len(page.lines) and q in collapse(page.line(line_no)):
        return line_no
    hits = [i for i, ln in enumerate(page.lines, start=1) if q in collapse(ln)]
    return hits[0] if len(hits) == 1 else None


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _interval_in_quote(value: float, unit: str, quote: str) -> bool:
    low = quote.lower()
    for word, (u, n) in WORD_INTERVALS.items():
        if re.search(rf"\b{word}\b", low) and u == unit and n == value:
            return True
    if unit == "days" and value == 1 and re.search(r"\b(each|every) day\b", low):
        return True
    if unit == "shifts" and value == 1 and re.search(r"\b(each|every) shift\b", low):
        return True
    return re.search(rf"(?<![\d.,]){re.escape(_num(value))}(?![\d.,])", quote.replace(",", "")) is not None


def _check(raw: dict, pages: dict[int, PdfPage]) -> PmTaskSuggestion | DroppedSuggestion:
    page_no = raw.get("page")
    title = raw.get("title")
    title = " ".join(title.split())[:300] if isinstance(title, str) else ""
    if not title:
        return DroppedSuggestion("no task title", page_no if isinstance(page_no, int) else None)
    if _BANNED.search(title):
        return DroppedSuggestion("states compatibility or safety; only people decide that", None, title)
    if not isinstance(page_no, int) or page_no not in pages:
        return DroppedSuggestion("cited page is not in the manual", None, title)
    quote = raw.get("quote")
    if not isinstance(quote, str):
        return DroppedSuggestion("no quote", page_no, title)
    line_no = _locate(pages[page_no], raw.get("line"), quote)
    if line_no is None:
        return DroppedSuggestion("quote not found on the cited page", page_no, title)
    exact = pages[page_no].line(line_no)
    unit = raw.get("interval_unit")
    value = raw.get("interval_value")
    if unit not in UNITS or isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 200000:
        return DroppedSuggestion("no interval stated", page_no, title)
    if not _interval_in_quote(float(value), unit, exact):
        return DroppedSuggestion("the interval is not in the quoted line", page_no, title)
    kind = raw.get("kind") if raw.get("kind") in TASK_KINDS else "other"
    days = hours = None
    if unit in UNIT_DAYS:
        days = max(1, min(3650, int(round(float(value) * UNIT_DAYS[unit]))))
    elif unit == "hours":
        hours = max(1, min(200000, int(round(float(value)))))
    fm = raw.get("failure_mode")
    fm = " ".join(fm.split())[:300] if isinstance(fm, str) and fm.strip() else None
    try:
        conf = float(raw.get("confidence", 0.5))
    except (TypeError, ValueError):
        conf = 0.5
    return PmTaskSuggestion(title=title, kind=kind, interval_value=float(value), interval_unit=unit,
                            interval_days=days, interval_hours=hours, failure_mode=fm, page=page_no, line=line_no,
                            quote=exact, confidence=round(min(AI_CONFIDENCE_CAP, max(0.0, conf)), 3))


def _prompt(lines: Sequence[CandidateLine], hint: Optional[str]) -> str:
    head = "Manual lines:\n"
    if hint:
        head = f"Machine (context only, may be wrong): {hint[:200]}\n\n" + head
    return head + "\n".join(f"[p{c.page} L{c.line}] {c.text[:MAX_LINE_CHARS]}" for c in lines)


def suggest_pm_tasks(llm: LLMClient, pages: Sequence[PdfPage], *, hint: Optional[str] = None,
                     known: frozenset[tuple[str, int]] | set = frozenset(),
                     max_lines_per_call: int = MAX_LINES_PER_CALL, max_calls: int = MAX_CALLS) -> PmTaskSuggestions:
    """Read the interval lines of a manual in bounded chunks; keep suggestions that pass the checks.
    ``known`` holds (title casefold, page) of tasks already suggested from this manual: never suggested twice."""
    if max_lines_per_call < 1 or max_calls < 0:
        raise ValueError("limits must be positive")
    by_page = {p.number: p for p in pages}
    out = PmTaskSuggestions()
    cands = candidate_lines(pages)
    budget = max_lines_per_call * max_calls
    todo = cands[:budget]
    out.skipped_lines = max(0, len(cands) - budget)
    seen = set(known)
    for i in range(0, len(todo), max_lines_per_call):
        msg = Message("user", _prompt(todo[i:i + max_lines_per_call], hint))
        got = None
        for _ in range(2):   # one retry on a malformed reply
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            out.calls += 1
            out.model = resp.model or out.model
            out.input_tokens += resp.usage.input_tokens
            out.output_tokens += resp.usage.output_tokens
            got = _parse(resp.text)
            if got is not None:
                break
        if got is None:
            out.failed_chunks += 1
            continue
        for raw in got:
            r = _check(raw, by_page)
            if isinstance(r, DroppedSuggestion):
                out.dropped.append(r)
                continue
            key = (r.title.casefold(), r.page)
            if key in seen:
                out.dropped.append(DroppedSuggestion("already suggested", r.page, r.title))
                continue
            seen.add(key)
            out.suggestions.append(r)
    return out


__all__ = ["AI_CONFIDENCE_CAP", "AI_LABEL", "ASSUMPTIONS", "FEATURE", "SYSTEM_PROMPT", "CandidateLine",
           "DroppedSuggestion", "PmTaskSuggestion", "PmTaskSuggestions", "candidate_lines", "suggest_pm_tasks"]
