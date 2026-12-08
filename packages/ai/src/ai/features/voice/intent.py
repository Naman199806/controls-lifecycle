"""Spoken (or typed) words -> one of the app's existing actions (brief 96). Fixed rules, no model.

Intents and the API each one maps to (the voice route calls nothing that writes; the confirm card does):

  ask_fault       "what's E-104 on capper 2?"           troubleshoot: the machine's confirmed fault library
  current_fault   "why is capper 2 down?"              live state of the line (brief 86)
  ask_stock       "do we have a 22F-D013N104?"         part availability (brief 90)
  log_event       "replaced the gripper pad"           POST /incidents/{id}/events (brief 88)   needs confirm
  handover        "hand over: waiting on the drive"    POST /incidents/{id}/events kind handover needs confirm
  open_incident   "open an incident on capper 2"       POST /incidents                          needs confirm
  unknown         anything else: the person types or says it again

The machine must be one of the line's machines (said by name, or the one the session is on). A machine that
belongs to another line is never acted on: ``problem`` says so and the route refuses.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Iterable, Literal, Optional, Sequence

from ai.features.voice.languages import fold, normalize_language
from ai.features.voice.lexicon import FAULT_WORDS, HANDOVER_TO, INTENT_WORDS, NUMBER_WORDS

IntentKind = Literal["ask_fault", "current_fault", "ask_stock", "log_event", "handover", "open_incident", "unknown"]
EventKind = Literal["action", "check", "part_used", "measurement", "note"]
Problem = Literal["needs_machine", "ambiguous_machine", "outside_line", "needs_catalog", "needs_code",
                  "needs_value", "not_understood"]

INTENTS: tuple[str, ...] = ("ask_fault", "current_fault", "ask_stock", "log_event", "handover", "open_incident",
                            "unknown")
WRITES: frozenset[str] = frozenset({"log_event", "handover", "open_incident"})
NEEDS_MACHINE: frozenset[str] = frozenset({"ask_fault", "log_event", "handover", "open_incident"})
MAX_TEXT = 1000


@dataclass(frozen=True)
class MachineName:
    id: str
    name: str


@dataclass(frozen=True)
class Intent:
    kind: IntentKind
    language: str
    transcript: str
    machine_id: Optional[str] = None
    machine_name: Optional[str] = None
    machine_source: Optional[Literal["said", "session"]] = None
    fault_code: Optional[str] = None
    catalog_number: Optional[str] = None
    event_kind: Optional[EventKind] = None
    result: Optional[Literal["worked", "did_not_work"]] = None
    value: Optional[float] = None
    unit: Optional[str] = None
    note: str = ""
    handover_to: Optional[str] = None
    problem: Optional[Problem] = None
    candidates: tuple[str, ...] = ()
    outside_machine: Optional[str] = None
    source: Literal["rules", "ai"] = "rules"
    matched: tuple[str, ...] = field(default=())   # which word lists fired, for the eval log

    @property
    def writes(self) -> bool:
        return self.kind in WRITES


# ---- text helpers ---------------------------------------------------------------------------

def _is_ascii(s: str) -> bool:
    return all(ord(c) < 128 for c in s)


def has_phrase(folded: str, phrase: str) -> bool:
    """Whole-word match for Latin phrases; substring for Devanagari and Chinese (no spaces between words)."""
    if not phrase:
        return False
    if _is_ascii(phrase):
        return re.search(rf"(?<![a-z0-9']){re.escape(phrase)}(?![a-z0-9])", folded) is not None
    return phrase in folded


def _fired(folded: str, key: str) -> bool:
    return any(has_phrase(folded, p) for words in INTENT_WORDS[key].values() for p in words)


_QUESTION_START = re.compile(
    r"^\s*(?:what|what's|whats|how|why|where|which|is|are|do|does|can|could|que|como|por que|donde|cual|cuantos|"
    r"o que|qual|onde|quantos|tem|क्या|कैसे|क्यों|कहाँ|कितने|tai sao|the nao|bao nhieu)\b", re.IGNORECASE)


def _is_question(raw: str, folded: str) -> bool:
    t = raw.strip()
    return (t.endswith(("?", "？", "吗")) or _QUESTION_START.search(folded) is not None
            or any(w in t for w in ("什么", "怎么", "为什么", "是不是", "là gì")))


# ---- entities -------------------------------------------------------------------------------

_CATALOG = re.compile(r"(?<![A-Za-z0-9])([A-Za-z0-9]+(?:[-/.][A-Za-z0-9]+)+|[A-Za-z]*\d[A-Za-z0-9]{6,})(?![A-Za-z0-9])")
_CODE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,3})\s?-?\s?(\d{1,5})(?![A-Za-z0-9.,]\d|\d)")
_CODE_ONLY = re.compile(r"^[A-Za-z]{1,3}-?\d{1,5}$")
_UNITS = (r"n·m|n\.m|nm|bar|psi|kpa|mpa|vac|vdc|volts?|v|amps?|ma|a|mm|cm|°c|degrees?|deg|c|rpm|hz|kw|w|"
          r"ohms?|Ω|%|ms|s|kg|lbs?|l/min|lpm|gpm|mbar")
_MEASURE = re.compile(rf"(?<![A-Za-z0-9.,])(-?\d+(?:[.,]\d+)?)\s*({_UNITS})(?![A-Za-z])", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![A-Za-z0-9.,])(-?\d+(?:[.,]\d+)?)(?![A-Za-z0-9])")


def _is_catalog(token: str) -> bool:
    alnum = re.sub(r"[^A-Za-z0-9]", "", token)
    if len(alnum) < 6 or not re.search(r"\d", alnum) or _CODE_ONLY.match(token):
        return False
    if re.fullmatch(r"\d+(?:[.,]\d+)?", token):      # a plain number, a decimal
        return False
    return bool(re.search(r"[A-Za-z]", alnum)) or "-" in token


def find_catalog(text: str) -> Optional[str]:
    for m in _CATALOG.finditer(text):
        tok = m.group(1).strip(".-/")
        if _is_catalog(tok):
            return tok.upper()
    return None


def find_fault_code(text: str) -> Optional[str]:
    """'E-104', 'e 104', 'F12' -> 'E-104' / 'F-12'; 'fault 104' / 'alarm 23' -> '104' / '23'."""
    for m in _CODE.finditer(text):
        whole = m.group(0)
        if find_catalog(whole):
            continue
        if re.search(r"\s", whole) and len(m.group(1)) > 1 and not m.group(1).isupper():
            continue        # "in 5", "at 6": a word and a number, not a spoken code like "E 104"
        return f"{m.group(1).upper()}-{m.group(2)}"
    folded = fold(text)
    for w in FAULT_WORDS:
        if _is_ascii(w):
            m = re.search(rf"(?<![a-z]){re.escape(w)}\s*(?:code|number|no\.?|#|codigo|numero|so)?\s*#?\s*(\d{{1,5}})"
                          r"(?![\d.,])", folded)
        else:
            m = re.search(re.escape(w) + r"\s*(?:代码|号|码)?\s*(\d{1,5})", folded)
        if m:
            return m.group(1)
    return None


def find_measurement(text: str) -> tuple[Optional[float], Optional[str]]:
    m = _MEASURE.search(text)
    if m:
        return float(m.group(1).replace(",", ".")), m.group(2)
    m = _NUMBER.search(text)
    if m:
        return float(m.group(1).replace(",", ".")), None
    return None, None


# ---- machines -------------------------------------------------------------------------------

def _name_variants(name: str) -> set[str]:
    """'Capper 2' -> {'capper 2', 'capper2', 'capper two', 'capper dos', ...}."""
    base = fold(re.sub(r"[#_]", " ", name))
    out = {base, re.sub(r"(?<=[^\W\d])\s+(?=\d)", "", base), re.sub(r"(?<=[^\W\d])(?=\d)", " ", base)}
    digits = re.findall(r"(?<!\d)(10|[1-9])(?!\d)", base)
    if digits:
        for word, d in NUMBER_WORDS.items():
            for v in list(out):
                if d in digits and re.search(rf"(?<!\d){d}(?!\d)", v):
                    out.add(re.sub(rf"\s*(?<!\d){d}(?!\d)", " " + word if _is_ascii(word) else word, v).strip())
    return {re.sub(r"\s+", " ", v).strip() for v in out if v.strip()}


def _spans(folded: str, machines: Sequence[MachineName]) -> list[tuple[int, int, MachineName]]:
    hits: list[tuple[int, int, MachineName]] = []
    for m in machines:
        best: Optional[tuple[int, int]] = None
        for v in _name_variants(m.name):
            if _is_ascii(v):
                rx = re.compile(rf"(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])")
            else:
                rx = re.compile(re.escape(v))
            for x in rx.finditer(folded):
                if best is None or x.end() - x.start() > best[1] - best[0]:
                    best = (x.start(), x.end())
        if best is not None:
            hits.append((best[0], best[1], m))
    return hits


def match_machine(text: str, machines: Sequence[MachineName]) -> tuple[Optional[MachineName], tuple[str, ...], int]:
    """(machine, ambiguous candidates, matched length). Longest name wins; a tie between two names is
    ambiguous, never a guess."""
    folded = fold(text)
    hits = _spans(folded, machines)
    if not hits:
        return None, (), 0
    longest = max(e - s for s, e, _ in hits)
    top = [m for s, e, m in hits if e - s == longest]
    names = {m.name for m in top}
    if len({m.id for m in top}) > 1:
        return None, tuple(sorted(names)), longest
    return top[0], (), longest


def _strip_names(text: str, machines: Sequence[MachineName]) -> str:
    """The text with machine names blanked out, so 'OP 20' is not read as fault code OP-20."""
    out = text
    variants = {v for m in machines for v in _name_variants(m.name) | {m.name}}
    for v in sorted(variants, key=len, reverse=True):
        if _is_ascii(v):
            out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(v)}(?![A-Za-z0-9])", " ", out, flags=re.IGNORECASE)
        else:
            out = out.replace(v, " ")
    return out


def _handover_to(text: str) -> Optional[str]:
    for w in HANDOVER_TO:
        if _is_ascii(w):
            m = re.search(rf"\b{w}\s+([A-ZÀ-Ý][\wÀ-ÿ'-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'-]+)?)", text)
        else:
            m = re.search(re.escape(w) + r"\s*(\S{1,20})", text)
        if m:
            name = m.group(1).strip(" ,.;:")
            if fold(name) not in ("the", "a", "next", "o", "a", "el", "la"):
                return name[:120]
    return None


# ---- the parser -----------------------------------------------------------------------------

def parse(text: str, language: str | None = "en", machines: Iterable[MachineName] = (), *,
          session_machine: Optional[MachineName] = None, outside: Iterable[MachineName] = ()) -> Intent:
    """One utterance -> one intent. ``machines`` are the line's; ``outside`` are machines the person may name
    but that belong to another line (named: refused, never acted on)."""
    lang = normalize_language(language)
    raw = re.sub(r"\s+", " ", (text or "")).strip()[:MAX_TEXT]
    inside = list(machines)
    other = list(outside)
    if not raw:
        return Intent(kind="unknown", language=lang, transcript="", problem="not_understood")
    folded = fold(raw)
    machine, candidates, mlen = match_machine(raw, inside)
    out_hit, _, olen = match_machine(raw, other)
    outside_name = out_hit.name if out_hit is not None and olen > mlen else None
    rest = _strip_names(raw, inside + other)

    fault = find_fault_code(rest)
    catalog = find_catalog(rest)
    fired = tuple(k for k in INTENT_WORDS if _fired(folded, k))
    question = _is_question(raw, folded)

    kind: IntentKind = "unknown"
    ev: Optional[EventKind] = None
    result = None
    value = unit = None
    problem: Optional[Problem] = None
    to = None

    if "handover" in fired:
        kind = "handover"
        to = _handover_to(raw)
    elif "open_incident" in fired:
        kind = "open_incident"
    elif not question and any(k in fired for k in ("part_used", "check", "tried", "measured", "worked",
                                                   "did_not_work")):
        kind = "log_event"
        if "did_not_work" in fired:
            result = "did_not_work"
        elif "worked" in fired:
            result = "worked"
        if "part_used" in fired:
            ev = "part_used" if catalog else "action"
        elif "measured" in fired:
            value, unit = find_measurement(rest)
            ev = "measurement" if value is not None else "check"
            if value is None:
                problem = "needs_value"
        elif "check" in fired:
            value, unit = find_measurement(rest)
            ev = "measurement" if unit else "check"
        else:
            ev = "action"
        if ev not in ("action", "part_used"):     # worked / didn't work is the result of a step tried
            result = None
    elif "stock" in fired and (catalog or not fault):
        kind = "ask_stock"
        if not catalog:
            problem = "needs_catalog"
    elif "current_fault" in fired and not (fault and "ask_fault" in fired and not _live_words(folded)):
        kind = "current_fault"
    elif fault:
        kind = "ask_fault"
    elif catalog:
        kind = "ask_stock"
    elif "ask_fault" in fired and any(has_phrase(folded, w) for w in FAULT_WORDS):
        kind, problem = "ask_fault", "needs_code"

    if kind == "unknown":
        return Intent(kind="unknown", language=lang, transcript=raw, problem="not_understood", matched=fired,
                      outside_machine=outside_name)

    m_source = None
    if machine is not None:
        m_source = "said"
    elif candidates:
        problem = problem or "ambiguous_machine"
    elif outside_name is not None:
        problem = "outside_line"
    elif session_machine is not None and kind != "ask_stock":
        machine, m_source = session_machine, "session"
    if machine is None and problem is None and kind in NEEDS_MACHINE:
        problem = "needs_machine"
    if outside_name is not None and m_source != "said":
        problem = "outside_line"

    return Intent(kind=kind, language=lang, transcript=raw,
                  machine_id=machine.id if machine else None, machine_name=machine.name if machine else None,
                  machine_source=m_source, fault_code=fault if kind in ("ask_fault", "open_incident") else None,
                  catalog_number=catalog if kind == "ask_stock" or ev == "part_used" else None, event_kind=ev,
                  result=result, value=value, unit=unit, note=_note(raw, kind), handover_to=to,
                  problem=problem, candidates=candidates, outside_machine=outside_name, matched=fired)


def _note(raw: str, kind: str) -> str:
    """What is logged: the words as said. For a handover, the part after "hand over to Raj:" when there is one."""
    if kind not in WRITES:
        return ""
    if kind == "handover":
        head, sep, tail = raw.partition(":") if ":" in raw else raw.partition("：")
        if sep and tail.strip() and len(head) <= 60 and _fired(fold(head), "handover"):
            return tail.strip()
    return raw


def _live_words(folded: str) -> bool:
    return any(has_phrase(folded, w) for w in ("right now", "current", "ahora", "agora", "abhi", "अभी",
                                               "hien tai", "现在", "当前"))


def with_machine(intent: Intent, machine: MachineName) -> Intent:
    """The same intent on a machine the person picked from the candidates (still on the line)."""
    problem = None if intent.problem in ("needs_machine", "ambiguous_machine") else intent.problem
    return replace(intent, machine_id=machine.id, machine_name=machine.name, machine_source="said",
                   candidates=(), problem=problem)


__all__ = ["INTENTS", "NEEDS_MACHINE", "WRITES", "EventKind", "Intent", "IntentKind", "MachineName", "Problem",
           "find_catalog", "find_fault_code", "find_measurement", "has_phrase", "match_machine", "parse",
           "with_machine"]
