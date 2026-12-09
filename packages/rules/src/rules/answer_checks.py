"""Answer checks (brief 120): every citation of an answer is checked against the plant's own files before it is shown.

Deterministic, no LLM, no network. Each check compares a citation with what is on file for the machine:

* **rung** (``RUNG-EXISTS-1``): the program has that routine and that rung (or ST line) number; when the answer
  quotes rung text, the rung contains it. A routine citation without a number checks that the routine exists.
* **manual page** (``MANUAL-PAGE-1``): the manual is on file, the page number is within it, and the quoted text is
  on that page (case, spacing, hyphenation and punctuation ignored; "..." splits a quote into parts that must
  appear in order).
* **storeroom part** (``STOREROOM-PART-1``): the catalog number (normalized with ``parser.normalize_catalog_number``)
  is in the plant's storeroom list; the quantity on hand and bins are reported, and a quantity the answer states
  must match it.
* **work order** (``WORK-ORDER-1``): the work order number is in the machine's history.

A citation that fails, or whose source is not on file, is "could not verify" with the reason in plain words. It
is never dropped silently and never shown as checked. Machine-record citations have nothing to compare against
and are "not checked".

The module also holds the fixed rules around the answer: whether its text suggests changing the machine (shown
with "verify before acting"), the fingerprint that stops an answer marked wrong being offered again unchanged,
and the per-line accuracy summary (share marked right, share with every citation verified, weekly trend).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from typing import Any, Iterable, Literal, Mapping, Optional, Protocol, Sequence

from parser import normalize_catalog_number
from pydantic import BaseModel, ConfigDict, Field

CHECKS_VERSION = "answer-checks-1.0.0"
CHECKS_SOURCE = f"Answer checks {CHECKS_VERSION} (packages/rules/src/rules/answer_checks.py)"
RULES = {
    "rung": "RUNG-EXISTS-1",
    "manual": "MANUAL-PAGE-1",
    "part": "STOREROOM-PART-1",
    "work_order": "WORK-ORDER-1",
    "other": "NOT-CHECKABLE-1",
}
COULD_NOT_VERIFY = "Could not verify"
VERIFY_BEFORE_ACTING = ("Verify before acting: check the cited rung, page or part yourself and follow your plant's "
                        "lockout procedure before you change anything on the machine.")
MAX_CITATIONS = 50
MAX_QUOTE = 2000
MIN_QUOTE_WORDS = 1

Kind = Literal["rung", "manual", "part", "work_order", "other"]
Status = Literal["verified", "not_verified", "not_checked"]
Verdict = Literal["right", "wrong", "partly"]
VERDICTS: tuple[str, ...] = ("right", "wrong", "partly")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


# ---- inputs ---------------------------------------------------------------------------------------

class CitationIn(_Frozen):
    """One citation of an answer, in the checker's terms (see ``from_answer_citation`` for the feature shapes)."""
    id: str = Field(max_length=300)
    kind: Kind
    label: str = Field(default="", max_length=300)
    program: Optional[str] = Field(default=None, max_length=200)
    routine: Optional[str] = Field(default=None, max_length=200)
    number: Optional[int] = Field(default=None, ge=0)
    document_id: Optional[str] = Field(default=None, max_length=100)
    page: Optional[int] = Field(default=None, ge=0)
    quote: Optional[str] = Field(default=None, max_length=MAX_QUOTE)
    catalog_number: Optional[str] = Field(default=None, max_length=100)
    qty: Optional[int] = Field(default=None, ge=0, description="A quantity on hand the answer states")
    work_order: Optional[str] = Field(default=None, max_length=100)


class RungLike(Protocol):
    program: str
    routine: str
    number: int
    text: str


class ProgramRung(_Frozen):
    program: str
    routine: str
    number: int
    text: str = ""
    comment: Optional[str] = None
    kind: str = "rung"


class ManualPageText(_Frozen):
    document_id: str
    page: int
    text: str
    title: Optional[str] = None


class StockLine(_Frozen):
    catalog_number: str
    qty_on_hand: int = 0
    bin_location: Optional[str] = None
    storeroom: Optional[str] = None


class Sources(BaseModel):
    """What is on file for the machine. ``None`` means that kind of source is not on file at all."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    rungs: Optional[list[Any]] = None                           # ProgramRung or parser RungInfo (duck typed)
    manual_pages: Optional[list[ManualPageText]] = None
    manual_page_counts: dict[str, int] = Field(default_factory=dict)   # document_id -> pages in the file
    manual_titles: dict[str, str] = Field(default_factory=dict)
    stock: Optional[list[StockLine]] = None
    work_orders: Optional[list[str]] = None


# ---- outputs --------------------------------------------------------------------------------------

class OpenTarget(_Frozen):
    """Where "open the source" goes, in one tap."""
    kind: Kind
    program: Optional[str] = None
    routine: Optional[str] = None
    number: Optional[int] = None
    document_id: Optional[str] = None
    page: Optional[int] = None
    catalog_number: Optional[str] = None
    bins: list[str] = Field(default_factory=list)
    work_order: Optional[str] = None


class CheckResult(_Frozen):
    citation_id: str
    kind: Kind
    label: str
    status: Status
    message: str = Field(description="Plain words; starts with 'Could not verify' when the check failed")
    rule: str
    source: str = CHECKS_SOURCE
    open: OpenTarget
    qty_on_hand: Optional[int] = None


class AnswerChecks(_Frozen):
    version: str = CHECKS_VERSION
    results: list[CheckResult]
    citation_count: int
    verified_count: int
    not_verified_count: int
    all_verified: bool = Field(description="Every checkable citation verified, and at least one citation checked")
    summary: str


# ---- text matching --------------------------------------------------------------------------------

_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                         " ": " ", "­": ""})


def normalize_text(text: str) -> str:
    """Lower case, line-break hyphens joined, punctuation and spacing folded: 'Over-\\nload  RESET.' -> 'overload reset'."""
    t = (text or "").translate(_QUOTES)
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", t)
    t = re.sub(r"[^0-9a-z]+", " ", t.lower())
    return " ".join(t.split())


def _in_order(parts: Sequence[str], hay: str, pad: str) -> bool:
    at = 0
    for p in parts:
        i = hay.find(f"{pad}{p}{pad}", at)
        if i < 0:
            return False
        at = i + len(p) + len(pad)
    return True


MIN_COMPACT_MATCH = 12


def quote_on_page(quote: str, page_text: str) -> bool:
    """True when every part of the quote (split on '...') is on the page, in order, as whole words. A quote of at
    least 12 letters and digits also matches with spaces ignored ('photo-eye' against 'photo-\\neye')."""
    parts = [normalize_text(p) for p in re.split(r"\.\.\.|…", quote or "")]
    parts = [p for p in parts if p]
    if not parts:
        return False
    page = normalize_text(page_text)
    if _in_order(parts, f" {page} ", " "):
        return True
    compact = [p.replace(" ", "") for p in parts]
    return sum(map(len, compact)) >= MIN_COMPACT_MATCH and _in_order(compact, page.replace(" ", ""), "")


# ---- citation shapes ------------------------------------------------------------------------------

_RUNG_TEXT = re.compile(r"^\s*(?P<prog>[^/\s][^/]*?)\s*/\s*(?P<rout>[^\s/][^/]*?)\s+(?P<k>rung|line)\s+(?P<n>\d+)\s*$",
                        re.IGNORECASE)
_PLC_ID = re.compile(r"^plc:(?P<prog>[^/]+)/(?P<rout>[^/#\s]+)(?:[#/ ](?:rung|line)?\s*(?P<n>\d+))?$", re.IGNORECASE)
_RUNG_IN_LABEL = re.compile(r"\b(?:rung|line)\s+(\d+)\b", re.IGNORECASE)


def parse_rung_citation(text: str) -> Optional[tuple[str, str, int]]:
    """'MainProgram/Faults rung 12' (brief 92's citation form) -> ('MainProgram', 'Faults', 12)."""
    m = _RUNG_TEXT.match(text or "")
    if not m:
        return None
    return m.group("prog"), m.group("rout"), int(m.group("n"))


def from_answer_citation(c: Mapping[str, Any]) -> CitationIn:
    """A citation as the troubleshoot, fault-trace, voice or chat answers return it -> CitationIn.

    Troubleshoot kinds: manual | fault_code | part | work_order | plc | machine (ids ``manual:<doc>:p<n>``,
    ``fault:<id>``, ``part:<catalog>``, ``wo:<id>``, ``plc:<program>/<routine>``, ``machine:<id>``).
    Fault-trace citations are strings like ``MainProgram/Faults rung 12``. Explicit fields win over ids.
    """
    raw_kind = str(c.get("kind") or "").lower()
    cid = str(c.get("id") or c.get("citation") or c.get("label") or "")[:300]
    label = str(c.get("label") or cid)[:300]
    quote = c.get("quote")
    quote = str(quote)[:MAX_QUOTE] if quote else None

    def _int(v: Any) -> Optional[int]:
        try:
            return int(v) if v is not None and str(v).strip() != "" else None
        except (TypeError, ValueError):
            return None

    if raw_kind in ("rung", "plc", "line") or parse_rung_citation(cid) or cid.lower().startswith("plc:"):
        prog, rout, num = c.get("program"), c.get("routine"), _int(c.get("number"))
        parsed = parse_rung_citation(cid) or parse_rung_citation(label)
        m = _PLC_ID.match(cid)
        if parsed:
            prog, rout, num = prog or parsed[0], rout or parsed[1], num if num is not None else parsed[2]
        elif m:
            prog, rout = prog or m.group("prog"), rout or m.group("rout")
            if num is None and m.group("n"):
                num = int(m.group("n"))
        if num is None:
            lm = _RUNG_IN_LABEL.search(label)
            num = int(lm.group(1)) if lm else None
        return CitationIn(id=cid, kind="rung", label=label, program=prog, routine=rout, number=num, quote=quote)
    if raw_kind in ("manual", "fault_code", "page") or cid.startswith("manual:"):
        doc, page = c.get("document_id"), _int(c.get("page"))
        m = re.match(r"^manual:(?P<doc>[^:]+):p(?P<p>\d+)$", cid)
        if m:
            doc, page = doc or m.group("doc"), page if page is not None else int(m.group("p"))
        return CitationIn(id=cid, kind="manual", label=label, document_id=str(doc) if doc else None, page=page,
                          quote=quote)
    if raw_kind in ("part", "storeroom", "bin") or cid.startswith("part:"):
        cat = c.get("catalog_number") or (cid.split(":", 1)[1] if cid.startswith("part:") else None)
        return CitationIn(id=cid, kind="part", label=label, catalog_number=str(cat)[:100] if cat else None,
                          qty=_int(c.get("qty")))
    if raw_kind == "work_order" or cid.startswith("wo:"):
        wo = c.get("work_order") or (cid.split(":", 1)[1] if cid.startswith("wo:") else None)
        return CitationIn(id=cid, kind="work_order", label=label, work_order=str(wo)[:100] if wo else None)
    return CitationIn(id=cid, kind="other", label=label)


# ---- checks ---------------------------------------------------------------------------------------

def _result(c: CitationIn, status: Status, message: str, open_: OpenTarget, qty: Optional[int] = None) -> CheckResult:
    return CheckResult(citation_id=c.id, kind=c.kind, label=c.label or c.id, status=status, message=message,
                       rule=RULES[c.kind], open=open_, qty_on_hand=qty)


def _fail(c: CitationIn, why: str, open_: OpenTarget) -> CheckResult:
    return _result(c, "not_verified", f"{COULD_NOT_VERIFY}: {why}", open_)


def _same(a: Optional[str], b: Optional[str]) -> bool:
    return (a or "").strip().lower() == (b or "").strip().lower()


def check_rung(c: CitationIn, rungs: Optional[Sequence[Any]]) -> CheckResult:
    o = OpenTarget(kind="rung", program=c.program, routine=c.routine, number=c.number)
    if not c.program or not c.routine:
        return _fail(c, "the citation does not name a program and routine.", o)
    where = f"{c.program}/{c.routine}"
    if rungs is None:
        return _fail(c, "no PLC program is on file for this machine.", o)
    in_routine = [r for r in rungs if _same(r.program, c.program) and _same(r.routine, c.routine)]
    if not in_routine:
        return _fail(c, f"routine {where} is not in the program on file.", o)
    prog, rout = in_routine[0].program, in_routine[0].routine
    o = OpenTarget(kind="rung", program=prog, routine=rout, number=c.number)
    if c.number is None:
        return _result(c, "verified", f"Routine {prog}/{rout} is in the program on file ({len(in_routine)} rungs).", o)
    hit = next((r for r in in_routine if int(r.number) == c.number), None)
    unit = getattr(hit or in_routine[0], "kind", "rung") or "rung"
    if hit is None:
        top = max(int(r.number) for r in in_routine)
        return _fail(c, f"{prog}/{rout} has no {unit} {c.number} (last is {unit} {top}).", o)
    if c.quote:
        body = " ".join(x for x in (getattr(hit, "text", ""), getattr(hit, "comment", None) or "") if x)
        if not quote_on_page(c.quote, body):
            return _fail(c, f"{prog}/{rout} {unit} {c.number} exists but does not contain the quoted logic.", o)
    return _result(c, "verified", f"{prog}/{rout} {unit} {c.number} is in the program on file.", o)


def check_manual(c: CitationIn, src: Sources) -> CheckResult:
    o = OpenTarget(kind="manual", document_id=c.document_id, page=c.page)
    if not c.document_id or c.page is None:
        return _fail(c, "the citation does not name a manual and page.", o)
    title = src.manual_titles.get(c.document_id) or "the manual"
    if src.manual_pages is None or (c.document_id not in src.manual_page_counts
                                    and not any(p.document_id == c.document_id for p in src.manual_pages)):
        return _fail(c, "that manual is not on file for this machine.", o)
    count = src.manual_page_counts.get(c.document_id)
    page = next((p for p in src.manual_pages if p.document_id == c.document_id and p.page == c.page), None)
    if page is None:
        if count is not None and not (1 <= c.page <= count):
            return _fail(c, f"{title} has {count} pages; there is no page {c.page}.", o)
        return _fail(c, f"page {c.page} of {title} could not be read.", o)
    if not c.quote:
        return _result(c, "verified", f"Page {c.page} is in {title} (no text was quoted to compare).", o)
    if not normalize_text(c.quote):
        return _fail(c, "the quoted text is empty.", o)
    if not quote_on_page(c.quote, page.text):
        return _fail(c, f"page {c.page} of {title} does not contain the quoted text.", o)
    return _result(c, "verified", f"Page {c.page} of {title} contains the quoted text.", o)


def check_part(c: CitationIn, stock: Optional[Sequence[StockLine]]) -> CheckResult:
    o = OpenTarget(kind="part", catalog_number=c.catalog_number)
    if not c.catalog_number:
        return _fail(c, "the citation does not name a catalog number.", o)
    base, _ = normalize_catalog_number(c.catalog_number)
    if not base:
        return _fail(c, "the catalog number is empty.", o)
    o = OpenTarget(kind="part", catalog_number=base)
    if stock is None:
        return _fail(c, "no storeroom list is on file for this plant.", o)
    lines = [s for s in stock if normalize_catalog_number(s.catalog_number)[0] == base]
    if not lines:
        return _fail(c, f"{base} is not in the storeroom list.", o)
    qty = sum(max(0, int(s.qty_on_hand or 0)) for s in lines)
    bins = list(dict.fromkeys(s.bin_location for s in lines if s.bin_location))
    o = OpenTarget(kind="part", catalog_number=base, bins=bins)
    where = f" (bin {', '.join(bins)})" if bins else ""
    if c.qty is not None and c.qty != qty:
        return CheckResult(citation_id=c.id, kind="part", label=c.label or c.id, status="not_verified",
                           message=f"{COULD_NOT_VERIFY}: the answer says {c.qty} on hand; the storeroom list shows {qty}{where}.",
                           rule=RULES["part"], open=o, qty_on_hand=qty)
    return _result(c, "verified", f"{base} is in the storeroom list: {qty} on hand{where}.", o, qty)


def check_work_order(c: CitationIn, orders: Optional[Sequence[str]]) -> CheckResult:
    o = OpenTarget(kind="work_order", work_order=c.work_order)
    if not c.work_order:
        return _fail(c, "the citation does not name a work order.", o)
    if orders is None:
        return _fail(c, "no work order history is on file for this machine.", o)
    if not any(_same(w, c.work_order) for w in orders):
        return _fail(c, f"work order {c.work_order} is not in this machine's history.", o)
    return _result(c, "verified", f"Work order {c.work_order} is in this machine's history.", o)


def check_citation(c: CitationIn, src: Sources) -> CheckResult:
    if c.kind == "rung":
        return check_rung(c, src.rungs)
    if c.kind == "manual":
        return check_manual(c, src)
    if c.kind == "part":
        return check_part(c, src.stock)
    if c.kind == "work_order":
        return check_work_order(c, src.work_orders)
    return _result(c, "not_checked", "Not checked: a machine record has nothing to compare against.",
                   OpenTarget(kind="other"))


def check_answer(citations: Sequence[CitationIn], src: Sources) -> AnswerChecks:
    """Check every citation (at most ``MAX_CITATIONS``; the rest are reported as could not verify)."""
    results = [check_citation(c, src) for c in citations[:MAX_CITATIONS]]
    for c in citations[MAX_CITATIONS:]:
        results.append(_fail(c, f"more than {MAX_CITATIONS} citations; this one was not checked.",
                             OpenTarget(kind=c.kind)))
    checked = [r for r in results if r.status != "not_checked"]
    ok = sum(1 for r in checked if r.status == "verified")
    bad = len(checked) - ok
    all_ok = bool(checked) and bad == 0
    if not results:
        summary = f"{COULD_NOT_VERIFY}: this answer cites no sources."
    elif not checked:
        summary = f"{COULD_NOT_VERIFY}: none of the cited sources can be checked against your files."
    elif bad:
        summary = f"{COULD_NOT_VERIFY}: {bad} of {len(checked)} cited sources did not check out."
    else:
        summary = f"All {len(checked)} cited sources checked against your files."
    return AnswerChecks(results=results, citation_count=len(results), verified_count=ok, not_verified_count=bad,
                        all_verified=all_ok, summary=summary)


# ---- around the answer ----------------------------------------------------------------------------

_ACTION_WORDS = re.compile(
    r"\b(replace|swap|reset|adjust|re-?tension|tighten|loosen|set|change|install|remove|disconnect|reconnect|"
    r"force|bypass|jumper|download|upload|edit|re-?wire|wire|calibrate|re-?teach|power[- ]cycle|cycle power|"
    r"restart|reboot|clear|override|lubricate|re-?align|align|drain|bleed)\b", re.IGNORECASE)


def changes_machine(text: str) -> bool:
    """True when the text tells someone to change something on the machine: shown with 'verify before acting'."""
    return bool(_ACTION_WORDS.search(text or ""))


def question_key(feature: str, machine_id: Optional[str], question: str) -> str:
    """Same feature, machine and question (case and spacing ignored) -> same key."""
    raw = json.dumps([feature, str(machine_id or ""), normalize_text(question)])
    return hashlib.sha256(raw.encode()).hexdigest()


def answer_hash(answer_text: str, citation_ids: Iterable[str]) -> str:
    """Same answer text and the same citations -> same hash ('the same answer, unchanged')."""
    raw = json.dumps([normalize_text(answer_text), sorted(set(citation_ids))])
    return hashlib.sha256(raw.encode()).hexdigest()


# ---- accuracy per line ----------------------------------------------------------------------------

class WeekCounts(_Frozen):
    period: date = Field(description="Monday of the week (UTC)")
    answers: int = Field(ge=0)
    all_verified: int = Field(ge=0)
    rated: int = Field(ge=0)
    right: int = Field(ge=0)
    wrong: int = Field(ge=0)
    partly: int = Field(ge=0)


class WeekShare(_Frozen):
    period: date
    answers: int
    rated: int
    share_right: Optional[float] = Field(description="right / rated, 0..1; None with nothing rated")
    share_verified: Optional[float] = Field(description="answers with every citation verified / answers")


class AccuracySummary(_Frozen):
    answers: int
    rated: int
    right: int
    wrong: int
    partly: int
    all_verified: int
    share_right: Optional[float]
    share_verified: Optional[float]
    trend: list[WeekShare]
    direction: Literal["up", "down", "flat", "not_enough_data"]
    headline: str
    pilot_evidence_value: Optional[float] = Field(
        description="Percent of answers with every citation verified: the 'cited answers verified' pilot criterion")
    source: str = CHECKS_SOURCE


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _share(n: int, d: int) -> Optional[float]:
    return round(n / d, 4) if d else None


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def accuracy_summary(weeks: Sequence[WeekCounts]) -> AccuracySummary:
    """Totals, shares and the weekly trend. Direction compares the share marked right of the last two rated weeks
    (a change under 5 points is flat)."""
    ws = sorted(weeks, key=lambda w: w.period)
    tot = {k: sum(getattr(w, k) for w in ws) for k in ("answers", "rated", "right", "wrong", "partly", "all_verified")}
    trend = [WeekShare(period=w.period, answers=w.answers, rated=w.rated, share_right=_share(w.right, w.rated),
                       share_verified=_share(w.all_verified, w.answers)) for w in ws]
    rated = [t for t in trend if t.share_right is not None]
    if len(rated) < 2:
        direction = "not_enough_data"
    else:
        delta = (rated[-1].share_right or 0) - (rated[-2].share_right or 0)
        direction = "flat" if abs(delta) < 0.05 else ("up" if delta > 0 else "down")
    sr, sv = _share(tot["right"], tot["rated"]), _share(tot["all_verified"], tot["answers"])
    if not tot["answers"]:
        headline = "No cited answers on this line yet."
    else:
        headline = (f"{_pct(sr)} of rated answers marked right ({tot['right']} of {tot['rated']}); "
                    f"{_pct(sv)} of answers had every citation verified ({tot['all_verified']} of {tot['answers']}).")
    return AccuracySummary(**tot, share_right=sr, share_verified=sv, trend=trend, direction=direction,
                           headline=headline, pilot_evidence_value=None if sv is None else round(sv * 100, 1))


__all__ = [
    "AccuracySummary", "AnswerChecks", "CHECKS_SOURCE", "CHECKS_VERSION", "COULD_NOT_VERIFY", "CheckResult",
    "CitationIn", "MAX_CITATIONS", "ManualPageText", "OpenTarget", "ProgramRung", "RULES", "Sources", "StockLine",
    "VERDICTS", "VERIFY_BEFORE_ACTING", "WeekCounts", "WeekShare", "accuracy_summary", "answer_hash",
    "changes_machine", "check_answer", "check_citation", "check_manual", "check_part", "check_rung",
    "check_work_order", "from_answer_citation", "normalize_text", "parse_rung_citation", "question_key",
    "quote_on_page", "week_start",
]
