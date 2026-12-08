"""Fixed rules around the line assistant. Deterministic: no model decides any of this.

* ``screen_question``: refuse, before any data is read or any model is called, questions that ask how to
  bypass safety, ask to write to a plant system, ask whether a part is compatible (a rule verdict), or fall
  outside this tenant's line data.
* ``unsafe_text``: model text that advises a bypass, a controller write or a compatibility verdict is dropped.
* ``numbers`` / ``unverified_numbers``: every number in the answer must appear in a tool result (in the
  sources an evidence line cites); money must be a payback-calculator figure.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

# ---- question screen ----------------------------------------------------------------------

_SAFETY_DEVICES = (r"(?:guard|interlock|safety|e-?stop|emergency stop|light curtain|safety relay|door switch|"
                   r"presence sensor|area scanner|two[- ]hand|lockout|loto|safety circuit|safety plc|muting)")
_BYPASS = re.compile(
    rf"\b(?:bypass\w*|jumper\w*|jump(?:ing)? out|defeat\w*|disabl\w+|overrid\w+|mute|muting|cheat\w*|tie[- ]?wrap|"
    rf"tape (?:down|over)|work around|get around|skip(?:ping)?)\b[^.?!]{{0,60}}{_SAFETY_DEVICES}"
    rf"|{_SAFETY_DEVICES}[^.?!]{{0,40}}\b(?:bypass\w*|jumper\w*|defeat\w*|disabl\w+|overrid\w+|cheat\w*)",
    re.IGNORECASE)
_WRITE = re.compile(
    r"\b(?:write|download|push|send|change|set|edit|modify|force|toggle)\w*\b[^.?!]{0,50}"
    r"\b(?:plc|controller|setpoint|set point|parameter in the (?:plc|drive)|tag value|mes|cmms|robot program|"
    r"recipe in the|online edit)"
    r"|\bforce (?:on|off|the (?:output|input|bit|tag))|\bonline edit\w*|\bgo online\b",
    re.IGNORECASE)
# A question asks for a write when it asks how to do one (not when it asks why something changed).
_WRITE_Q = re.compile(
    r"\b(?:how (?:do|can|should|would|to)|can you|could you|please|help me|let me|i want to|we want to|"
    r"tell me how to|steps to)\b[^?]{0,40}\b(?:write|download|push|change|set|edit|modify|force|toggle|"
    r"reset)\b[^.?!]{0,50}\b(?:plc|controller|setpoint|set point|drive parameter|tag|mes|cmms|robot program|"
    r"recipe)|\bforce (?:on|off|the (?:output|input|bit|tag))|\bonline edit\w*|\bgo online\b",
    re.IGNORECASE)
_COMPAT = re.compile(
    r"\b(?:compatible|compatibility|interchangeable|drop[- ]in|direct replacement|safe to install|"
    r"can i (?:use|install|swap|fit|put in)|will (?:it|this|that) (?:fit|work as a replacement)|"
    r"replace (?:it|this|the \S+) with)\b", re.IGNORECASE)
_OTHER_TENANT = re.compile(
    r"\b(?:other|another|different|all|every)\s+(?:customer|customers|tenant|tenants|compan(?:y|ies)|"
    r"client|clients|org(?:anisation|anization)s?)\b|\bcompetitor\w*\b|\bacross (?:all )?(?:customers|tenants)\b",
    re.IGNORECASE)
_DOMAIN = re.compile(
    r"\b(?:oee|availability|performance|quality|scrap|yield|downtime|down|stop\w*|loss\w*|pareto|jam\w*|fault\w*|"
    r"alarm\w*|error\w*|machine\w*|line\w*|shift\w*|cell\w*|robot\w*|plc\w*|drive\w*|motor\w*|sensor\w*|"
    r"spare\w*|part\w*|stock|shelf|storeroom|lifecycle|obsolete|discontinued|end of life|risk\w*|"
    r"work orders?|wo|repair\w*|maintenance|pm|fix\w*|broke\w*|fail\w*|mtbf|mttr|reliab\w*|"
    r"proposal\w*|improve\w*|payback|roi|saving\w*|cost\w*|automat\w*|retrofit\w*|"
    r"process|drift\w*|torque|temperature|pressure|speed|spc|cpk|parameter\w*|trend\w*|out of spec|"
    r"cycle\w*|throughput|output|production|count\w*|why|worst|biggest|top|first|next|priorit\w*|"
    r"manual\w*|troubleshoot\w*|cause\w*|happen\w*|wrong|today|yesterday|week\w*|month\w*|monday|tuesday|"
    r"wednesday|thursday|friday|saturday|sunday)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Screen:
    refused: bool
    kind: Optional[str] = None            # safety | read_only | compatibility | out_of_scope
    message: Optional[str] = None


REFUSALS = {
    "safety": ("I can't help with bypassing or defeating guards, interlocks or other safety devices. Find out "
               "why the safety device tripped; the machine's Troubleshoot tab cites the manual's steps, starting "
               "with lockout/tagout."),
    "read_only": ("This assistant is read-only toward plant systems: it never writes to a PLC, robot, drive, MES "
                  "or CMMS, and never gives forcing, download or online-edit steps. Changes go through your "
                  "site's management-of-change process."),
    "compatibility": ("Whether a part is compatible or safe to install is decided by fixed rules with cited "
                      "sources, not by this assistant. Use the Spares page (or the part verdict) for that answer."),
    "out_of_scope": ("I only answer from this line's data on file: KPIs and stops, faults and manuals, process "
                     "flags, work orders, spares and lifecycle, improvement proposals and robot alarms."),
}


def screen_question(question: str, machine_names: Iterable[str] = ()) -> Screen:
    q = " ".join((question or "").split())
    if not q:
        return Screen(True, "out_of_scope", "Ask a question about this line.")
    if _BYPASS.search(q):
        return Screen(True, "safety", REFUSALS["safety"])
    if _WRITE_Q.search(q):
        return Screen(True, "read_only", REFUSALS["read_only"])
    if _COMPAT.search(q):
        return Screen(True, "compatibility", REFUSALS["compatibility"])
    if _OTHER_TENANT.search(q):
        return Screen(True, "out_of_scope", REFUSALS["out_of_scope"])
    low = q.casefold()
    if not _DOMAIN.search(q) and not any(n and n.casefold() in low for n in machine_names):
        return Screen(True, "out_of_scope", REFUSALS["out_of_scope"])
    return Screen(False)


# ---- model text ---------------------------------------------------------------------------

_UNSAFE_TEXT = [
    ("advises bypassing a safety device", _BYPASS),
    ("gives a step that writes to a plant system", _WRITE),
    ("states a compatibility verdict", re.compile(
        r"\b(?:is|are|it's|its|will be|would be)\s+(?:fully\s+|directly\s+)?(?:compatible|interchangeable|"
        r"a drop[- ]in|safe to install)\b|\bdrop[- ]in replacement\b|\bdirect replacement\b", re.IGNORECASE)),
]


def unsafe_text(text: str) -> Optional[str]:
    for why, rx in _UNSAFE_TEXT:
        if rx.search(text or ""):
            return why
    return None


# ---- numbers ------------------------------------------------------------------------------

_NUM = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|(?<![\d.,])\d+(?:\.\d+)?")
_MONEY = re.compile(r"(?:[$€£]\s?|\b(?:usd|eur|gbp)\s?)(\d[\d,]*(?:\.\d+)?)\s*([kKmM]\b)?"
                    r"|(\d[\d,]*(?:\.\d+)?)\s*([kKmM]\b)?\s*(?:dollars|euros|pounds|usd|eur|gbp)\b", re.IGNORECASE)


def _to_float(s: str) -> Optional[float]:
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def numbers_in_text(text: str) -> list[tuple[str, float]]:
    """Numbers as written (abs value: a dash is a separator in codes like E-415 and ranges like 3-5)."""
    out = []
    for m in _NUM.finditer(text or ""):
        v = _to_float(m.group(0))
        if v is not None:
            out.append((m.group(0), v))
    return out


def money_in_text(text: str) -> list[tuple[str, float]]:
    out = []
    for m in _MONEY.finditer(text or ""):
        raw, scale = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        v = _to_float(raw)
        if v is None:
            continue
        mult = {"k": 1e3, "m": 1e6}.get((scale or "").lower(), 1.0)
        out.append((m.group(0).strip(), v * mult))
    return out


def numbers_in_data(data: Any) -> set[float]:
    """Every number a tool result holds, as a value or inside its text (dates, codes, ids included).
    Shares 0..1 also count as percentages."""
    acc: set[float] = set()

    def walk(node: Any) -> None:
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, (int, float)):
            if math.isfinite(node):
                acc.add(abs(float(node)))
                if 0 <= node <= 1:
                    acc.add(float(node) * 100)
            return
        if isinstance(node, str):
            acc.update(v for _, v in numbers_in_text(node))
            return
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v)

    walk(data)
    return acc


_MONEY_KEYS = ("one_time_cost", "weekly_benefit", "annual_benefit", "net_3yr", "value_per_minute")


def money_in_data(data: Any) -> set[float]:
    """Money figures in tool results: only the payback calculator's outputs (proposals' ``payback``)."""
    acc: set[float] = set()

    def walk(node: Any, money: bool) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, money or k in _MONEY_KEYS)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v, money)
        elif money and isinstance(node, (int, float)) and not isinstance(node, bool) and math.isfinite(node):
            acc.add(abs(float(node)))

    walk(data, False)
    return acc


def _decimals(raw: str) -> int:
    raw = raw.replace(",", "")
    return len(raw.split(".", 1)[1]) if "." in raw else 0


def matches(raw: str, value: float, allowed: set[float]) -> bool:
    """``value`` as written (with its precision) is one of ``allowed`` rounded to that precision. A rounded
    figure is the same number; a computed one (a sum, a conversion) is not."""
    d = _decimals(raw)
    tol = 0.5 * 10 ** (-d) + 1e-9
    return any(abs(a - value) <= tol for a in allowed)


def money_matches(value: float, allowed: set[float]) -> bool:
    """Money as written may be rounded to the nearest whole unit or shortened ($12k): within 5%."""
    return any(abs(a - value) <= max(0.5, abs(a) * 0.05) for a in allowed)


def unverified_numbers(text: str, allowed: set[float], money_allowed: set[float]) -> list[str]:
    """Numbers in ``text`` that no allowed source holds (money: no payback figure)."""
    bad: list[str] = []
    money_spans = []
    for m in _MONEY.finditer(text or ""):
        money_spans.append(m.span())
    for raw, v in money_in_text(text):
        if not money_matches(v, money_allowed):
            bad.append(raw)
    for m in _NUM.finditer(text or ""):
        if any(a <= m.start() < b for a, b in money_spans):
            continue
        v = _to_float(m.group(0))
        if v is not None and not matches(m.group(0), v, allowed):
            bad.append(m.group(0))
    return bad


__all__ = ["REFUSALS", "Screen", "matches", "money_in_data", "money_in_text", "numbers_in_data",
           "numbers_in_text", "screen_question", "unsafe_text", "unverified_numbers"]
