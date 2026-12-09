"""Repeat faults without failure codes (brief 118): deterministic grouping of free-text work orders.

Most plants' CMMS histories have no failure codes, or codes nobody keeps up. This groups failure work
orders per machine by the first rule that applies, in this order:

1. ``failure_code``: the order's own failure code, letters and digits only ("COMM-LOSS" = "COMMLOSS").
2. ``fault_code_in_text``: a fault code written in the description (``FAULT_CODE_PATTERNS``: FANUC
   "SRVO-062" / "srvo 062" / "SRVO062", drive "F004" / "F4", Siemens "F07801" / "A01234", "Error 21",
   "ALM 12"). The same code is one group however it is typed.
3. ``failure_code_map``: a confirmed entry of the plant's failure-code map (pattern -> code): every word of
   the pattern is in the normalised description. Longest pattern wins. Only confirmed entries apply.
4. ``description``: the normalised description (lower case, ``SYNONYMS`` folded, ``STOP_WORDS`` and the
   machine's own name dropped, part numbers kept as ``part:<catalog number>``). Orders join the earliest
   group of the same machine whose first order shares at least ``SIMILARITY`` of its words (Jaccard).

Two or more orders in a group is a repeat fault. For description groups the words every order shares are
the group's label, and ``suggest_failure_codes`` proposes a failure-code map entry (pattern -> code) that a
person confirms; nothing is applied until then.

Pure: no clock, no I/O, no LLM. Orders are sorted (opened, id) before grouping, so the same orders give the
same groups in any input order. Nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence

from parser import normalize_catalog_number

METHOD_VERSION = "repeat-faults-2026-12"
SIMILARITY = 0.5
REPEAT_MIN = 2
MAX_LABEL_WORDS = 4
BASES = ("failure_code", "fault_code_in_text", "failure_code_map", "description")

SYNONYMS: dict[str, str] = {
    "comm": "comms", "com": "comms", "communication": "comms", "communications": "comms", "coms": "comms",
    "lost": "loss", "lose": "loss", "losing": "loss", "dropped": "loss", "drop": "loss", "drops": "loss",
    "jammed": "jam", "jamming": "jam", "jams": "jam", "stuck": "jam", "blocked": "jam", "blockage": "jam",
    "broke": "break", "broken": "break", "breaking": "break", "breaks": "break", "snapped": "break",
    "torn": "break", "tear": "break",
    "batt": "battery", "batteries": "battery", "bat": "battery", "bzal": "battery",
    "alm": "alarm", "alarms": "alarm", "alrm": "alarm",
    "flt": "fault", "faulted": "fault", "faults": "fault", "faulting": "fault", "tripped": "fault",
    "trip": "fault", "trips": "fault", "error": "fault", "err": "fault",
    "vfd": "drive", "inverter": "drive", "drv": "drive", "drives": "drive",
    "sensors": "sensor", "prox": "sensor", "proximity": "sensor", "photoeye": "sensor", "eye": "sensor",
    "leaking": "leak", "leaks": "leak", "leaked": "leak",
    "overheating": "overheat", "overheated": "overheat", "hot": "overheat",
    "undervolt": "undervoltage", "uv": "undervoltage", "overvolt": "overvoltage", "ov": "overvoltage",
    "motors": "motor", "mtr": "motor",
    "rbt": "robot", "bot": "robot",
}
STOP_WORDS = frozenset({
    "a", "an", "the", "on", "at", "in", "of", "to", "and", "or", "for", "with", "was", "is", "are", "be", "been",
    "again", "no", "not", "from", "by", "after", "during", "please", "pls", "still", "also", "into", "out", "up",
    "replaced", "replace", "replacing", "reset", "repaired", "repair", "fixed", "fix", "checked", "check",
    "adjusted", "adjust", "cleared", "clear", "found", "tech", "called", "call", "line", "machine", "issue",
    "problem", "it", "its", "has", "had", "have", "did", "do", "new", "old", "per", "x",
})

#: (regex on the upper-cased text, canonical form). Canonical forms keep the number without leading zeros,
#: except FANUC codes which keep three digits ("SRVO-062"), as FANUC writes them.
_FANUC = ("SRVO|MOTN|INTP|SYST|PRIO|HOST|TPIF|SPOT|CVIS|PALT|DMER|SEAL|ACAL|APSH|MACR|MEMO|PROG|SSPC|TOOL|COND|"
          "ARC|JOG")
FAULT_CODE_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(rf"\b({_FANUC})[\s\-_]?(\d{{1,4}})\b"), "fanuc"),
    (re.compile(r"\b(F)-?(\d{1,5})\b"), "drive"),                 # PowerFlex F004 / F4, SINAMICS F07801
    (re.compile(r"\b(A)(\d{5})\b"), "drive"),                      # SINAMICS alarms A07910 (5 digits only)
    (re.compile(r"\b(ERROR|ERR|ALARM|ALM|FAULT CODE|FAULT|CODE)[\s\-#:]*(\d{1,5})\b"), "generic"),
)
_GENERIC = {"ERROR": "ERR", "ERR": "ERR", "ALARM": "ALM", "ALM": "ALM", "FAULT CODE": "CODE", "FAULT": "CODE",
            "CODE": "CODE"}
_PART = re.compile(r"\b(\d{4}[A-Z]?-[A-Z0-9]{2,}(?:[-/][A-Z0-9]+)*|\d{2,3}[A-Z]-[A-Z0-9]{5,}(?:-[A-Z0-9]+)*|"
                   r"6ES7\s?\d{3}-\w{5}-\w{4}|[A-Z]\d{2}[A-Z]-\d{4}-[A-Z0-9]{4})\b")
_WORD = re.compile(r"[a-z]+|\d+")
_ALNUM = re.compile(r"[^A-Z0-9]")


# ---- normalising one order -----------------------------------------------------------------------------

def codes_in_text(text: Optional[str]) -> tuple[str, ...]:
    """Fault codes written in a description, canonical, in text order, no repeats."""
    up = (text or "").upper()
    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for rx, kind in FAULT_CODE_PATTERNS:
        for m in rx.finditer(up):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            p, n = m.group(1), int(m.group(2))
            if kind == "fanuc":
                code = f"{p}-{n:03d}"
            elif kind == "drive":
                code = f"{p}{n}"
            else:
                code = f"{_GENERIC[p]}-{n}"
            taken.append((m.start(), m.end()))
            found.append((m.start(), code))
    out: list[str] = []
    for _, c in sorted(found):
        if c not in out:
            out.append(c)
    return tuple(out)


def parts_in_text(text: Optional[str]) -> tuple[str, ...]:
    out: list[str] = []
    for m in _PART.finditer((text or "").upper()):
        base, _ = normalize_catalog_number(m.group(1))
        if base not in out:
            out.append(base)
    return tuple(out)


def _machine_words(machine: Optional[str]) -> set[str]:
    words = set()
    for t in _WORD.findall((machine or "").lower()):
        t = SYNONYMS.get(t, t)
        words.add(str(int(t)) if t.isdigit() else t)
    return words


def description_words(text: Optional[str], *, machine: Optional[str] = None) -> tuple[str, ...]:
    """The words that describe the fault, in text order, no repeats (codes and part numbers removed)."""
    up = (text or "").upper()
    for rx, _ in FAULT_CODE_PATTERNS:
        up = rx.sub(" ", up)
    up = _PART.sub(" ", up)
    drop = _machine_words(machine)
    out: list[str] = []
    for t in _WORD.findall(up.lower()):
        t = SYNONYMS.get(t, t)
        if t.isdigit():
            t = str(int(t))
        if t in STOP_WORDS or t in drop or len(t) == 1 and not t.isdigit():
            continue
        if t not in out:
            out.append(t)
    return tuple(out)


def code_key(code: Optional[str]) -> str:
    """A failure code as one key: letters and digits only, upper case."""
    return _ALNUM.sub("", (code or "").upper())


@dataclass(frozen=True)
class CodeMapEntry:
    pattern: str                        # words, space separated (as ``suggest_failure_codes`` writes them)
    code: str


def _map_code(words: Sequence[str], code_map: Sequence[CodeMapEntry]) -> Optional[str]:
    have = set(words)
    best: Optional[tuple[int, str]] = None
    for e in code_map:
        pw = set(e.pattern.split())
        if pw and pw <= have:
            cand = (-len(pw), e.code.strip().upper())
            if best is None or cand < best:
                best = cand
    return best[1] if best else None


# ---- grouping ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Keyed:
    order: Any
    basis: str                          # one of BASES
    key: str                            # the code, or "" for description (decided by clustering)
    label: str                          # the code as shown (a mapped code as the person confirmed it)
    words: tuple[str, ...]              # description words (+ part:<n>)
    parts: tuple[str, ...]
    codes: tuple[str, ...]              # codes found in the text


def key_order(o: Any, code_map: Sequence[CodeMapEntry] = ()) -> Keyed:
    """Rules 1-3 for one order (``o`` needs id, machine, failure_code, description; part_refs optional)."""
    desc = getattr(o, "description", None)
    parts = tuple(dict.fromkeys((*getattr(o, "part_refs", ()), *parts_in_text(desc))))
    words = description_words(desc, machine=getattr(o, "machine", None))
    words = tuple(dict.fromkeys((*words, *(f"part:{p}" for p in parts))))
    codes = codes_in_text(desc)
    own = code_key(getattr(o, "failure_code", None))
    if own:
        return Keyed(o, "failure_code", own, own, words, parts, codes)
    if codes:
        return Keyed(o, "fault_code_in_text", codes[0], codes[0], words, parts, codes)
    mapped = _map_code([w for w in words if not w.startswith("part:")], code_map)
    if mapped:
        return Keyed(o, "failure_code_map", code_key(mapped), mapped, words, parts, codes)
    return Keyed(o, "description", "", "", words, parts, codes)


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa | sb else 1.0


@dataclass(frozen=True)
class FaultGroup:
    machine_id: Optional[str]
    machine: str
    basis: str                          # failure_code | fault_code_in_text | failure_code_map | description
    key: str                            # the code, or the label for description groups
    label: str                          # what a person reads: "SRVO-062", "comms loss hmi"
    order_ids: tuple[str, ...]          # sorted (opened, id)
    words: tuple[str, ...]              # words every order shares (description groups)
    parts: tuple[str, ...]              # part numbers named on any of the orders
    codes: tuple[str, ...]              # fault codes written on any of the orders

    @property
    def by(self) -> str:
        """Brief 107's two-way split: grouped by a code, or by the description."""
        return "description" if self.basis == "description" else "failure_code"

    @property
    def occurrences(self) -> int:
        return len(self.order_ids)


def _sort_key(o: Any) -> tuple[str, str]:
    at = getattr(o, "opened_at", None)
    return (at.isoformat() if at is not None else "", str(o.id))


def _machine(o: Any) -> tuple[Optional[str], str]:
    return getattr(o, "machine_id", None), (getattr(o, "machine", None) or "Unmatched asset").strip()


def _label(words: Sequence[str]) -> str:
    plain = [w for w in words if not w.startswith("part:")]
    return " ".join(plain[:MAX_LABEL_WORDS]) or "no description"


def group_orders(orders: Iterable[Any], *, code_map: Sequence[CodeMapEntry] = ()) -> list[FaultGroup]:
    """All groups (single orders included), largest first, then machine, then label."""
    keyed = [key_order(o, code_map) for o in sorted(orders, key=_sort_key)]
    coded: dict[tuple, list[Keyed]] = defaultdict(list)
    clusters: dict[tuple, list[list[Keyed]]] = defaultdict(list)
    for k in keyed:
        mk = _machine(k.order)
        if k.basis != "description":
            coded[(mk, k.basis, k.key)].append(k)
            continue
        best, best_score = None, 0.0
        for c in clusters[mk]:
            s = jaccard(k.words, c[0].words) if (k.words or c[0].words) else 1.0
            if s >= SIMILARITY and s > best_score:
                best, best_score = c, s
        if best is None:
            clusters[mk].append([k])
        else:
            best.append(k)
    out: list[FaultGroup] = []

    def _parts(ks: Sequence[Keyed]) -> tuple[str, ...]:
        return tuple(sorted({p for k in ks for p in k.parts}))

    def _codes(ks: Sequence[Keyed]) -> tuple[str, ...]:
        return tuple(sorted({c for k in ks for c in k.codes}))

    for ((mid, mname), basis, key), ks in coded.items():
        common = [w for w in ks[0].words if all(w in k.words for k in ks)]
        out.append(FaultGroup(mid, mname, basis, key, ks[0].label, tuple(str(k.order.id) for k in ks), tuple(common),
                              _parts(ks), _codes(ks)))
    for (mid, mname), cs in clusters.items():
        for ks in cs:
            common = [w for w in ks[0].words if all(w in k.words for k in ks)] or list(ks[0].words)
            label = _label(common)
            out.append(FaultGroup(mid, mname, "description", label, label, tuple(str(k.order.id) for k in ks),
                                  tuple(common), _parts(ks), _codes(ks)))
    out.sort(key=lambda g: (-g.occurrences, g.machine, g.label, g.order_ids))
    return out


def repeat_groups(orders: Iterable[Any], *, code_map: Sequence[CodeMapEntry] = (),
                  min_count: int = REPEAT_MIN) -> list[FaultGroup]:
    return [g for g in group_orders(orders, code_map=code_map) if g.occurrences >= min_count]


# ---- failure-code map suggestions ----------------------------------------------------------------------

@dataclass(frozen=True)
class CodeSuggestion:
    pattern: str                        # the words a description must contain
    code: str                           # proposed failure code (a person may change it before confirming)
    label: str
    occurrences: int
    machines: tuple[str, ...]
    order_ids: tuple[str, ...]          # evidence: the work orders it rests on


def suggest_code(words: Sequence[str]) -> str:
    plain = [w for w in words if not w.startswith("part:")][:MAX_LABEL_WORDS]
    return "-".join(w.upper() for w in plain)[:40] or "UNCODED"


def suggest_failure_codes(groups: Iterable[FaultGroup], *, min_count: int = REPEAT_MIN) -> list[CodeSuggestion]:
    """One suggestion per distinct pattern of the repeat description groups, most orders first."""
    by_pattern: dict[str, list[FaultGroup]] = defaultdict(list)
    for g in groups:
        if g.basis != "description" or g.occurrences < min_count:
            continue
        plain = [w for w in g.words if not w.startswith("part:")]
        if not plain:
            continue
        by_pattern[" ".join(sorted(plain))].append(g)
    out = []
    for pattern, gs in by_pattern.items():
        first = sorted(gs, key=lambda g: (-g.occurrences, g.machine))[0]
        out.append(CodeSuggestion(
            pattern=pattern, code=suggest_code(first.words), label=first.label,
            occurrences=sum(g.occurrences for g in gs), machines=tuple(sorted({g.machine for g in gs})),
            order_ids=tuple(i for g in sorted(gs, key=lambda g: g.machine) for i in g.order_ids)))
    return sorted(out, key=lambda s: (-s.occurrences, s.pattern))


__all__ = [
    "BASES", "CodeMapEntry", "CodeSuggestion", "FAULT_CODE_PATTERNS", "FaultGroup", "Keyed", "METHOD_VERSION",
    "REPEAT_MIN", "SIMILARITY", "STOP_WORDS", "SYNONYMS", "code_key", "codes_in_text", "description_words",
    "group_orders", "jaccard", "key_order", "parts_in_text", "repeat_groups", "suggest_code",
    "suggest_failure_codes",
]
