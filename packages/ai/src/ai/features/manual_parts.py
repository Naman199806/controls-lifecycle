"""Manual lines the parts-table rules could not read -> proposed spare-part rows, each with evidence.

The rules in ``parser.documents`` run first. This feature only sees their leftover ``candidates``.
Every proposal must quote a line of the manual: deterministic post-checks keep a proposal only when
its quote is found on the cited page and its part number is inside that quote. The kept evidence is
the exact extracted line, not the model's copy of it.

AI proposes; a person confirms in the review queue. Nothing here says a part is compatible, a
replacement, or safe to install.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional, Sequence

from parser.core.catalog import normalize_catalog_number
from parser.documents import CandidateLine, PdfPage, canonical_manufacturer, collapse, is_part_number

from ai.core.llm import LLMClient, Message

FEATURE = "manual_parts"
MAX_LINES_PER_CALL = 80
MAX_CALLS = 5
MAX_LINE_CHARS = 300
MAX_TOKENS = 2048
AI_CONFIDENCE_CAP = 0.9   # an AI row never looks as certain as a rule-read table row

SYSTEM_PROMPT = """You read lines from an industrial machine's OEM manual and list the spare parts \
they name.

Rules:
- Use only the lines given. Each line starts with its location, like [p12 L7]: page 12, line 7.
- Propose a part only when a line names a part number, order code or catalog number. Copy the part \
number exactly as printed. Never complete, correct or guess a number.
- "quote" must be copied character for character from that one line (without the [p L] prefix).
- quantity is the number of pieces the line states, or null. manufacturer only if the line names it, \
else null.
- Do NOT say whether a part is compatible, a valid replacement, or safe to install.
- Reply with one JSON object and nothing else: {"parts": [{"page": int, "line": int, "quote": str, \
"part_number": str, "description": str or null, "quantity": int or null, "manufacturer": str or null, \
"confidence": number 0..1}]}. Use {"parts": []} when no line names a part.
"""


@dataclass(frozen=True)
class ManualPartProposal:
    part_number: str
    catalog_number: str
    series: Optional[str]
    description: Optional[str]
    quantity: Optional[int]
    manufacturer: Optional[str]
    page: int
    line: int
    quote: str                    # exact extracted line from the manual (verified, not the model's text)
    confidence: float
    origin: str = "ai"


@dataclass(frozen=True)
class DroppedProposal:
    reason: str
    page: Optional[int] = None
    part_number: Optional[str] = None


@dataclass
class ManualPartsResult:
    proposals: list[ManualPartProposal] = field(default_factory=list)
    dropped: list[DroppedProposal] = field(default_factory=list)
    calls: int = 0
    failed_chunks: int = 0        # chunks whose replies were not valid JSON twice
    skipped_lines: int = 0        # candidates beyond MAX_CALLS * MAX_LINES_PER_CALL


def _prompt(lines: Sequence[CandidateLine], hint: Optional[str]) -> str:
    head = "Manual lines:\n"
    if hint:
        head = (f"Machine (context only, may be wrong): {hint[:200]}\n\n") + head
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
    if not isinstance(data, dict) or not isinstance(data.get("parts"), list):
        return None
    return [p for p in data["parts"] if isinstance(p, dict)]


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s).upper()


def _locate(page: PdfPage, line_no: object, quote: str) -> Optional[int]:
    """Line number on ``page`` whose text contains ``quote`` (whitespace-insensitive), else None.
    The cited line wins; otherwise the quote must match exactly one line of the page."""
    q = collapse(quote)
    if len(q) < 4:
        return None
    if isinstance(line_no, int) and 1 <= line_no <= len(page.lines) and q in collapse(page.line(line_no)):
        return line_no
    hits = [i for i, ln in enumerate(page.lines, start=1) if q in collapse(ln)]
    return hits[0] if len(hits) == 1 else None


def _check(raw: dict, pages: dict[int, PdfPage]) -> ManualPartProposal | DroppedProposal:
    page_no = raw.get("page")
    pn = raw.get("part_number")
    quote = raw.get("quote")
    if not isinstance(pn, str) or not is_part_number(pn):
        return DroppedProposal("part number is missing or not a valid part number",
                               page_no if isinstance(page_no, int) else None, pn if isinstance(pn, str) else None)
    pn = pn.strip()
    if not isinstance(page_no, int) or page_no not in pages:
        return DroppedProposal("cited page is not in the manual", None, pn)
    if not isinstance(quote, str):
        return DroppedProposal("no quote", page_no, pn)
    line_no = _locate(pages[page_no], raw.get("line"), quote)
    if line_no is None:
        return DroppedProposal("quote not found on the cited page", page_no, pn)
    exact = pages[page_no].line(line_no)
    if _squash(pn) not in _squash(exact):
        return DroppedProposal("part number is not in the quoted line", page_no, pn)

    qty = raw.get("quantity")
    if isinstance(qty, bool) or not isinstance(qty, int) or not (1 <= qty <= 99_999) \
            or not re.search(rf"(?<!\d){qty}(?!\d)", exact.replace(pn, " ")):
        qty = None                                   # a quantity the line does not state is dropped
    mfr = raw.get("manufacturer")
    mfr = canonical_manufacturer(mfr) if isinstance(mfr, str) else None
    if mfr and _squash(mfr) not in _squash(exact) and _squash(str(raw.get("manufacturer"))) not in _squash(exact):
        mfr = None                                   # only a manufacturer the line names is kept
    desc = raw.get("description")
    desc = " ".join(desc.split())[:200] if isinstance(desc, str) and desc.strip() else None
    try:
        conf = float(raw.get("confidence", 0.5))
    except (TypeError, ValueError):
        conf = 0.5
    base, series = normalize_catalog_number(pn)
    return ManualPartProposal(part_number=pn, catalog_number=base, series=series, description=desc, quantity=qty,
                              manufacturer=mfr, page=page_no, line=line_no, quote=exact,
                              confidence=round(min(AI_CONFIDENCE_CAP, max(0.0, conf)), 3))


def propose_manual_parts(
    llm: LLMClient, pages: Sequence[PdfPage], candidates: Sequence[CandidateLine], *,
    known: frozenset[tuple[str, Optional[str], int]] | set = frozenset(), hint: Optional[str] = None,
    max_lines_per_call: int = MAX_LINES_PER_CALL, max_calls: int = MAX_CALLS,
) -> ManualPartsResult:
    """Ask the model about ``candidates`` in bounded chunks; keep only proposals that pass the checks.

    ``known`` holds (catalog_number, series, page) of rows the rules already read: never proposed twice.
    """
    if max_lines_per_call < 1 or max_calls < 0:
        raise ValueError("limits must be positive")
    by_page = {p.number: p for p in pages}
    out = ManualPartsResult()
    budget = max_lines_per_call * max_calls
    todo = list(candidates)[:budget]
    out.skipped_lines = max(0, len(candidates) - budget)
    seen = set(known)
    for i in range(0, len(todo), max_lines_per_call):
        chunk = todo[i:i + max_lines_per_call]
        msg = Message("user", _prompt(chunk, hint))
        parts = None
        for _ in range(2):  # one retry on a malformed reply
            resp = llm.complete([msg], system=SYSTEM_PROMPT, max_tokens=MAX_TOKENS, temperature=0.0)
            out.calls += 1
            parts = _parse(resp.text)
            if parts is not None:
                break
        if parts is None:
            out.failed_chunks += 1
            continue
        for raw in parts:
            got = _check(raw, by_page)
            if isinstance(got, DroppedProposal):
                out.dropped.append(got)
                continue
            key = (got.catalog_number, got.series, got.page)
            if key in seen:
                out.dropped.append(DroppedProposal("already read from the parts table", got.page, got.part_number))
                continue
            seen.add(key)
            out.proposals.append(got)
    return out


__all__ = ["AI_CONFIDENCE_CAP", "FEATURE", "DroppedProposal", "ManualPartProposal", "ManualPartsResult", "SYSTEM_PROMPT", "propose_manual_parts"]
