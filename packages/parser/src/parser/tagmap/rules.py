"""Fixed naming rules for the five roles. Deterministic: tokens in a tag's name and description, its data type
and, for Logix programs, how the logic uses it. No LLM, no network. The rules and weights are plain data, so a
reviewer can read them; every point a candidate scores becomes an Evidence line shown to the person.

The vocabulary follows ISA-88 / PackML state names (ANSI/ISA-TR88.00.02) and common Rockwell, Siemens and
Mitsubishi tag-naming habits. A suggestion is a proposal: a person confirms it, and the live check
(`confirm.py`) has the last word.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

BOOLS = frozenset({"BOOL", "BIT", "BOOLEAN"})
WORDS = frozenset({"DINT", "INT", "UINT", "UDINT", "DWORD", "WORD", "LINT", "SINT", "USINT", "ULINT"})
NUMBERS = WORDS | {"REAL", "LREAL", "COUNTER"}

_SPLIT = re.compile(r"[^A-Za-z0-9]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def tokens(text: str) -> list[str]:
    """'Capper_RunningFB' -> ['capper', 'running', 'fb']."""
    out: list[str] = []
    for part in _SPLIT.split(text or ""):
        if part:
            out.extend(t.lower() for t in _CAMEL.split(part) if t)
    return out


def joined(text: str) -> str:
    return "".join(tokens(text))


@dataclass(frozen=True)
class RoleRule:
    role: str
    types: frozenset[str]                  # accepted data types (upper case)
    name_strong: tuple[str, ...]           # contained in the joined name: strong evidence
    name_weak: tuple[str, ...]             # a whole token of the name: weak evidence
    desc_words: tuple[str, ...]            # phrases in the description
    reject: tuple[str, ...]                # whole name tokens that disqualify the tag for this role
    min_score: int = 5


RULES: dict[str, RoleRule] = {
    "run_state": RoleRule(
        "run_state", BOOLS,
        name_strong=("running", "machinerun", "motorrun", "isrun", "inrun", "runstate", "runfb", "runsts",
                     "producing", "inproduction", "autorun", "cycling", "stateexecute"),
        name_weak=("run", "execute", "active"),
        desc_words=("running", "run state", "in production", "producing", "machine run", "motor run", "run aux",
                    "aux contact"),
        reject=("cmd", "command", "request", "req", "enable", "enab", "permissive", "perm", "ready", "start",
                "stop", "stopped", "fault", "alarm", "estop", "sp", "setpoint", "hmi", "pb", "button", "lamp",
                "light", "timer", "tmr", "preset", "count", "speed", "trip", "hold", "idle", "done", "dn"),
    ),
    "good_count": RoleRule(
        "good_count", NUMBERS,
        name_strong=("goodcount", "goodcnt", "partcount", "partscount", "partcnt", "productcount", "prodcount",
                     "unitcount", "goodparts", "goodunits", "outcount", "partsmade", "totalcount", "productioncount",
                     "packcount", "casecount", "bottlecount", "piececount", "partcounter", "stacked", "packed", "filled",
                     "capped", "labeled", "palletized", "boxcount"),
        name_weak=("count", "counter", "cnt", "parts", "produced", "ctr", "qty"),
        desc_words=("good count", "good parts", "part count", "parts produced", "production count",
                    "units produced", "good units", "total count", "pieces", "cases packed", "counter"),
        reject=("reject", "rej", "scrap", "bad", "waste", "preset", "pre", "setpoint", "sp", "limit", "target",
                "downtime", "fault", "alarm", "retry", "jam", "sec", "secs", "min", "hours", "timer", "rate",
                "speed", "reset", "max"),
    ),
    "fault_code": RoleRule(
        "fault_code", WORDS | BOOLS,
        name_strong=("faultcode", "faultword", "faultnum", "faultid", "faultno", "alarmcode", "alarmword",
                     "alarmnum", "alarmid", "errorcode", "errcode", "errorword", "errornum", "activefault",
                     "activealarm", "currentfault", "faultstate", "faultreason", "alarmbits", "faultbits"),
        name_weak=("fault", "faults", "alarm", "alarms", "flt", "err", "error"),
        desc_words=("fault code", "fault word", "alarm word", "alarm code", "alarm bits", "error code",
                    "active fault", "fault number", "hmi alarm"),
        reject=("reset", "ack", "acknowledge", "present", "timer", "tmr", "count", "preset", "ons", "latched",
                "lamp", "beacon", "horn", "any", "clear", "run", "hmi"),
    ),
    "cycle_complete": RoleRule(
        "cycle_complete", BOOLS,
        name_strong=("cyclecomplete", "cycledone", "cyclepulse", "cycleend", "cyclefinished", "cycledn",
                     "cycdone", "cyccomplete", "cycpulse", "partdone", "partcomplete", "indexdone",
                     "indexcomplete", "endofcycle", "cycleons", "cyclecmpl"),
        name_weak=("cycle", "cyc"),
        desc_words=("cycle complete", "cycle done", "cycle pulse", "end of cycle", "cycle finished", "part done",
                    "index complete"),
        reject=("cmd", "request", "req", "start", "enable", "timer", "tmr", "count", "preset", "time", "ack", "ons",
                "os", "osr"),
    ),
    "e_stop": RoleRule(
        "e_stop", BOOLS,
        name_strong=("estop", "emergencystop", "emstop", "emergstop", "nothalt", "nothaus", "emergency", "estp"),
        name_weak=(),
        desc_words=("emergency stop", "e-stop", "estop", "e stop", "emergency", "not-halt", "nothalt"),
        reject=("reset", "ack", "lamp", "cmd", "command", "timer", "tmr", "count", "bypass", "light", "hmi",
                "fault", "alarm", "code"),
    ),
}

# E-stop circuits are normally closed: a tag named OK / healthy / released is TRUE while the machine may run.
OK_WORDS = frozenset({"ok", "healthy", "good", "released", "clear", "safe", "closed", "normal"})
STOPPED_WORDS = frozenset({"active", "pressed", "tripped", "engaged", "stopped", "asserted", "hit"})


def polarity_of(name: str, description: str | None) -> str | None:
    toks = set(tokens(name)) | set(tokens(description or ""))
    if toks & OK_WORDS:
        return "true_means_ok"
    if toks & STOPPED_WORDS:
        return "true_means_stopped"
    return None
