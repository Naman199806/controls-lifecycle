"""Manual lines the fault-table rules could not read -> proposed fault-code rows, each with evidence.

``parser.documents.fault_codes`` runs first; this sees only its leftover ``candidates``. Deterministic
post-checks keep a proposal only when its quote is on the cited page, its code is in that quote, and
its meaning (and any cause or remedy it keeps) is text found on that page. The kept quote is the exact
extracted line, never the model's copy. AI proposes; a person confirms in the review queue.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional, Sequence

from parser.documents import PdfPage, collapse
from parser.documents.fault_codes import FaultCandidate, is_fault_code, normalize_fault_code

from ai.core.llm import LLMClient, Message

FEATURE = "fault_codes"
MAX_LINES_PER_CALL = 80
MAX_CALLS = 5
MAX_LINE_CHARS = 300
MAX_TOKENS = 2048
AI_CONFIDENCE_CAP = 0.9

SYSTEM_PROMPT = """You read lines from an industrial machine's OEM manual and list the alarm, fault, \
error or warning codes they define.

Rules:
- Use only the lines given. Each line starts with its location, like [p12 L7]: page 12, line 7.
- Propose a code only when a line prints the code and says what it means. Copy the code exactly as \
printed. Never invent a code, a cause or a remedy.
- "quote" must be copied character for character from that one line (without the [p L] prefix).
- meaning, causes and remedy must be words from that page, copied as printed; use null or [] when \
the manual does not say.
- Never suggest bypassing guards, interlocks or safety circuits, and never suggest writing to a \
controller.
- Reply with one JSON object and nothing else: {"faults": [{"page": int, "line": int, "quote": str, \
"code": str, "meaning": str, "causes": [str], "remedy": str or null, "confidence": number 0..1}]}. \
Use {"faults": []} when no line defines a code.
"""


@dataclass(frozen=True)
class FaultCodeProposal:
    code: str
    code_key: str
    meaning: str
    causes: tuple[str, ...]
    remedy: Optional[str]
    page: int
    line: int
    line_end: int
    quote: str                  # exact extracted line (verified)
    confidence: float
    origin: str = "ai"

    def key(self) -> tuple[str, int]:
        return (self.code_key, self.page)


@dataclass(frozen=True)
class DroppedFault:
    reason: str
    page: Optional[int] = None
    code: Optional[str] = None


@dataclass
class FaultCodesResult:
    proposals: list[FaultCodeProposal] = field(default_factory=list)
    dropped: list[DroppedFault] = field(default_factory=list)
    calls: int = 0
    failed_chunks: int = 0
    skipped_lines: int = 0


def _prompt(lines: Sequence[FaultCandidate], hint: Optional[str]) -> str:
    head = "Manual lines:\n"
    if hint:
        head = f"Machine (context only, may be wrong): {hint[:200]}\n\n" + head
    return head + "\n".join(f"[p{c.page} L{c.line}] {c.text[:MAX_LINE_CHARS]}" for c in lines)


def _parse(text: str) -> Optional[list[dict]]:
    s = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("faults"), list):
        return None
    return [f for f in data["faults"] if isinstance(f, dict)]


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s).upper()


def _locate(page: PdfPage, line_no: object, quote: str) -> Optional[int]:
    q = collapse(quote)
    if len(q) < 4:
        return None
    if isinstance(line_no, int) and 1 <= line_no <= len(page.lines) and q in collapse(page.line(line_no)):
        return line_no
    hits = [i for i, ln in enumerate(page.lines, start=1) if q in collapse(ln)]
    return hits[0] if len(hits) == 1 else None


def _on_page(text: object, page: PdfPage) -> Optional[str]:
    """``text`` collapsed, when it appears on the page (case and whitespace insensitive), else None."""
    if not isinstance(text, str) or not text.strip():
        return None
    t = collapse(text)[:1000]
    return t if t.lower() in collapse(page.text).lower() else None


def _check(raw: dict, pages: dict[int, PdfPage]) -> FaultCodeProposal | DroppedFault:
    page_no, code, quote = raw.get("page"), raw.get("code"), raw.get("quote")
    if not isinstance(code, str) or not is_fault_code(code):
        return DroppedFault("code is missing or not a fault code", page_no if isinstance(page_no, int) else None,
                            code if isinstance(code, str) else None)
    code = code.strip()
    if not isinstance(page_no, int) or page_no not in pages:
        return DroppedFault("cited page is not in the manual", None, code)
    page = pages[page_no]
    if not isinstance(quote, str):
        return DroppedFault("no quote", page_no, code)
    line_no = _locate(page, raw.get("line"), quote)
    if line_no is None:
        return DroppedFault("quote not found on the cited page", page_no, code)
    exact = page.line(line_no)
    if _squash(code) not in _squash(exact):
        return DroppedFault("code is not in the quoted line", page_no, code)
    meaning = _on_page(raw.get("meaning"), page)
    if meaning is None:
        return DroppedFault("meaning is not text from the cited page", page_no, code)
    causes = raw.get("causes")
    causes = tuple(c for c in (_on_page(x, page) for x in (causes if isinstance(causes, list) else [])) if c)
    remedy = _on_page(raw.get("remedy"), page)
    try:
        conf = float(raw.get("confidence", 0.5))
    except (TypeError, ValueError):
        conf = 0.5
    return FaultCodeProposal(code=code, code_key=normalize_fault_code(code), meaning=meaning, causes=causes[:10],
                             remedy=remedy, page=page_no, line=line_no, line_end=line_no, quote=exact,
                             confidence=round(min(AI_CONFIDENCE_CAP, max(0.0, conf)), 3))


def propose_fault_codes(
    llm: LLMClient, pages: Sequence[PdfPage], candidates: Sequence[FaultCandidate], *,
    known: frozenset[tuple[str, int]] | set = frozenset(), hint: Optional[str] = None,
    max_lines_per_call: int = MAX_LINES_PER_CALL, max_calls: int = MAX_CALLS,
) -> FaultCodesResult:
    """Ask the model about ``candidates`` in bounded chunks; keep only proposals that pass the checks.
    ``known`` holds (code_key, page) of rows the rules already read: never proposed twice."""
    if max_lines_per_call < 1 or max_calls < 0:
        raise ValueError("limits must be positive")
    by_page = {p.number: p for p in pages}
    out = FaultCodesResult()
    budget = max_lines_per_call * max_calls
    todo = list(candidates)[:budget]
    out.skipped_lines = max(0, len(candidates) - budget)
    seen = set(known)
    for i in range(0, len(todo), max_lines_per_call):
        msg = Message("user", _prompt(todo[i:i + max_lines_per_call], hint))
        faults = None
        for _ in range(2):  # one retry on a malformed reply
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            out.calls += 1
            faults = _parse(resp.text)
            if faults is not None:
                break
        if faults is None:
            out.failed_chunks += 1
            continue
        for raw in faults:
            got = _check(raw, by_page)
            if isinstance(got, DroppedFault):
                out.dropped.append(got)
                continue
            if got.key() in seen:
                out.dropped.append(DroppedFault("already read from the fault table", got.page, got.code))
                continue
            seen.add(got.key())
            out.proposals.append(got)
    return out


__all__ = ["AI_CONFIDENCE_CAP", "FEATURE", "SYSTEM_PROMPT", "DroppedFault", "FaultCodeProposal", "FaultCodesResult",
           "propose_fault_codes"]
