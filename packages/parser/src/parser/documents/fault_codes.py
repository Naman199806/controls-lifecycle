"""Alarm / fault tables in manual text -> fault-code rows, by fixed rules. No LLM (brief 73).

A table starts at a header line whose cells (split on runs of 2+ spaces, as layout text extraction
keeps columns apart) name a code column and at least one of meaning, cause or remedy. Each following
line whose cells sit under those columns and whose code cell is a fault code becomes a row, citing
its page, line and the exact extracted line(s). A line with text only under the meaning / cause /
remedy columns continues the row above (manuals wrap long remedies); its text joins that row and the
quote keeps both lines, exactly as extracted.

Lines the rules cannot read (merged columns, codes in running text on fault pages) are returned as
``candidates`` for a person or the AI (``ai.features.troubleshoot``) to look at. Never guessed here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Iterable, Optional

from parser.documents.pdf import PdfPage

MAX_CANDIDATES = 400
MAX_ROWS = 5000
MAX_FIELD_CHARS = 1000
_END_AFTER_MISSES = 3          # this many unreadable lines in a row close a table
_ALIGN_SLACK = 2               # a cell may start this many characters left of its column
_MAX_WRAP_LINES = 4            # continuation lines joined to one row at most

_CELL = re.compile(r"\S+(?: \S+)*")      # a run of text with single spaces inside: one cell
# A fault / alarm code as printed: E-101, F30001, AL.16, Err 21, 0x1A3F, 16. At most 12 characters,
# at least one digit, no spaces except one after a short letter prefix ("Err 21", "ALM 016").
_CODE = re.compile(r"^(?=[^ ]*\d|[A-Za-z]{1,5} \d)(?:[A-Za-z]{1,5} )?[A-Za-z0-9][A-Za-z0-9.\-_#/]{0,11}$")
_FAULT_PAGE = re.compile(r"alarm|fault|error|warning|trouble|diagnos|st[öo]rung|fehler", re.IGNORECASE)
_CAUSE_SPLIT = re.compile(r"\s*(?:;|•|•|·)\s*")

# Header cell (letters and digits only, lower case) -> field.
HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "code": ("code", "faultcode", "faultno", "faultnumber", "fault", "alarm", "alarmno", "alarmcode",
             "alarmnumber", "alarmid", "error", "errorcode", "errorno", "errornumber", "errno", "err",
             "id", "no", "nr", "number", "display", "displaycode", "fehlernr", "fehlercode", "alarmnr",
             "faultid", "warningno", "warning", "message", "messageno"),
    "meaning": ("meaning", "description", "desc", "alarmtext", "faulttext", "errortext", "text", "name",
                "alarmname", "faultname", "alarmmessage", "faultdescription", "errordescription",
                "errormessage", "designation", "bedeutung", "meldung", "meldetext", "details", "condition",
                "messagetext"),
    "cause": ("cause", "causes", "possiblecause", "possiblecauses", "probablecause", "probablecauses",
              "likelycause", "reason", "reasons", "ursache", "source"),
    "remedy": ("remedy", "remedies", "action", "actions", "correctiveaction", "correctiveactions", "solution",
               "countermeasure", "countermeasures", "fix", "troubleshooting", "measure", "measures",
               "abhilfe", "response", "whattodo", "check", "checks"),
}
_ALIAS_TO_FIELD = {a: f for f, aliases in HEADER_ALIASES.items() for a in aliases}
_TEXT_FIELDS = ("meaning", "cause", "remedy")


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9ö]", "", s.lower())


def is_fault_code(raw: str) -> bool:
    s = (raw or "").strip()
    return 1 <= len(s) <= 12 and bool(_CODE.match(s))


def normalize_fault_code(raw: str) -> str:
    """Lookup key: upper case, letters and digits only, leading zeros of a number dropped.
    'E-101' == 'e 101'; 'AL.016' == 'AL16'; 'Err 0021' == 'ERR21'."""
    s = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())
    return re.sub(r"(?<!\d)0+(?=\d)", "", s)


def split_causes(raw: Optional[str]) -> tuple[str, ...]:
    """'a; b' or '• a • b' -> ('a', 'b'). Blank -> ()."""
    if not raw or not raw.strip():
        return ()
    return tuple(p.strip(" -") for p in _CAUSE_SPLIT.split(raw.strip()) if p.strip(" -"))


def collapse(text: str) -> str:
    return " ".join(text.split())


@dataclass(frozen=True)
class FaultCodeRow:
    code: str                       # as printed
    code_key: str                   # normalize_fault_code(code)
    meaning: Optional[str]
    causes: tuple[str, ...]
    remedy: Optional[str]
    page: int
    line: int                       # first line of the row
    line_end: int                   # last line (wrapped rows span several)
    quote: str                      # the exact extracted line(s), joined with newlines
    origin: str = "rule"            # "rule" (this module) or "ai" (ai.features.troubleshoot)

    def key(self) -> tuple[str, int]:
        return (self.code_key, self.page)


@dataclass(frozen=True)
class FaultCandidate:
    page: int
    line: int
    text: str
    reason: str                     # "unparsed_table_row" | "fault_page_text"


@dataclass(frozen=True)
class FaultTableHeader:
    page: int
    line: int
    columns: tuple[Optional[str], ...]
    starts: tuple[int, ...] = ()


@dataclass
class FaultCodeExtraction:
    rows: list[FaultCodeRow] = field(default_factory=list)
    candidates: list[FaultCandidate] = field(default_factory=list)
    tables: list[FaultTableHeader] = field(default_factory=list)
    candidates_truncated: bool = False


def _spans(line: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group(0)) for m in _CELL.finditer(line.expandtabs(8))]


def detect_fault_header(line: str) -> Optional[tuple[Optional[str], ...]]:
    """Field per column when ``line`` is an alarm / fault table header, else None."""
    cs = [c for _, c in _spans(line)]
    if len(cs) < 2:
        return None
    cols: list[Optional[str]] = []
    seen: set[str] = set()
    for c in cs:
        f = _ALIAS_TO_FIELD.get(_key(c))
        if f in seen:
            f = None
        if f:
            seen.add(f)
        cols.append(f)
    if "code" not in seen or not seen & set(_TEXT_FIELDS):
        return None
    if cols[0] != "code":          # the code is the first column of every fault table we read
        return None
    if sum(1 for f in cols if f is None) > len(cols) // 2:
        return None
    return tuple(cols)


def _cells(header: FaultTableHeader, line: str) -> Optional[dict[str, str]]:
    """Cells keyed by the field of the column they sit under, or None when the line does not fit."""
    vals: dict[str, str] = {}
    used: set[int] = set()
    for start, text in _spans(line):
        col = -1
        for i, cstart in enumerate(header.starts):
            if cstart <= start + _ALIGN_SLACK:
                col = i
        if col < 0 or col in used:
            return None
        used.add(col)
        f = header.columns[col]
        if f:
            vals[f] = text.strip()
    return vals


def _clip(s: Optional[str]) -> Optional[str]:
    return s[:MAX_FIELD_CHARS] if s else None


def _new_row(vals: dict[str, str], page: PdfPage, n: int, line: str) -> Optional[FaultCodeRow]:
    code = vals.get("code", "")
    if not is_fault_code(code) or not any(vals.get(f) for f in _TEXT_FIELDS):
        return None
    return FaultCodeRow(code=code, code_key=normalize_fault_code(code), meaning=_clip(vals.get("meaning")),
                        causes=split_causes(_clip(vals.get("cause"))), remedy=_clip(vals.get("remedy")),
                        page=page.number, line=n, line_end=n, quote=line)


def _continue(row: FaultCodeRow, vals: dict[str, str], n: int, line: str) -> FaultCodeRow:
    def join(a: Optional[str], b: Optional[str]) -> Optional[str]:
        return _clip(collapse(f"{a or ''} {b}")) if b else a

    causes = row.causes
    if vals.get("cause"):
        more = split_causes(vals["cause"])
        causes = (*causes[:-1], collapse(f"{causes[-1]} {more[0]}"), *more[1:]) if causes and more else causes + more
    return replace(row, meaning=join(row.meaning, vals.get("meaning")), causes=causes,
                   remedy=join(row.remedy, vals.get("remedy")), line_end=n, quote=f"{row.quote}\n{line}")


def _code_led(line: str) -> bool:
    """Running text that starts with a fault code: 'W-07 Lubrication due ...', 'F0001: Overcurrent'."""
    words = line.split()
    if len(words) < 2:
        return False
    first = words[0].rstrip(":=-")
    if not is_fault_code(first):
        return False
    # A bare number ("12 Alarm list") is a section heading unless a separator follows it.
    return bool(re.search(r"[A-Za-z]", first)) or words[0].endswith(":") or words[1] in ("-", "–", "=", ":")


def extract_fault_codes(pages: Iterable[PdfPage], *, max_candidates: int = MAX_CANDIDATES) -> FaultCodeExtraction:
    """Rows from every fault table (tables may continue onto the next page) plus leftover lines."""
    out = FaultCodeExtraction()
    seen: set[tuple[str, int]] = set()
    header: Optional[FaultTableHeader] = None

    def candidate(page: int, n: int, text: str, reason: str) -> None:
        if len(out.candidates) >= max_candidates:
            out.candidates_truncated = True
            return
        out.candidates.append(FaultCandidate(page, n, text.strip(), reason))

    def flush(row: Optional[FaultCodeRow]) -> None:
        if row is not None and row.key() not in seen and len(out.rows) < MAX_ROWS:
            seen.add(row.key())
            out.rows.append(row)

    for page in pages:
        fault_page = bool(_FAULT_PAGE.search(page.text))
        misses = 0
        carried = header is not None
        open_row: Optional[FaultCodeRow] = None
        wraps = 0
        for n, line in enumerate(page.lines, start=1):
            if not line.strip():
                continue
            h = detect_fault_header(line)
            if h is not None:
                flush(open_row)
                open_row = None
                header = FaultTableHeader(page.number, n, h, tuple(s for s, _ in _spans(line)))
                out.tables.append(header)
                misses, carried = 0, False
                continue
            if header is not None:
                vals = _cells(header, line)
                row = _new_row(vals, page, n, line) if vals is not None else None
                if carried:
                    carried = False
                    if row is None:          # the new page does not continue the table
                        header = None
                if header is not None and row is not None:
                    flush(open_row)
                    open_row, wraps, misses = row, 0, 0
                    continue
                if (header is not None and vals and open_row is not None and "code" not in vals
                        and wraps < _MAX_WRAP_LINES and set(vals) <= set(_TEXT_FIELDS)):
                    open_row = _continue(open_row, vals, n, line)
                    wraps += 1
                    continue
            if header is not None:
                flush(open_row)
                open_row = None
                if _code_led(line):
                    misses = 0
                    candidate(page.number, n, line, "unparsed_table_row")
                    continue
                misses += 1
                if misses >= _END_AFTER_MISSES:
                    header = None
                continue
            if fault_page and _code_led(line):
                candidate(page.number, n, line, "fault_page_text")
        flush(open_row)
    return out


__all__ = ["FaultCandidate", "FaultCodeExtraction", "FaultCodeRow", "FaultTableHeader", "HEADER_ALIASES",
           "MAX_CANDIDATES", "detect_fault_header", "extract_fault_codes", "is_fault_code", "normalize_fault_code",
           "split_causes"]
