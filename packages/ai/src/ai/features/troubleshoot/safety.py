"""Safety guardrails for the troubleshooting assistant. Fixed rules, no LLM (brief 73).

* A question asking to bypass a guard, interlock or safety circuit is refused before any model call.
* A question asking to write to a controller (download, force, change a setpoint or parameter) is
  refused: the product is read-only toward PLCs, drives and robots.
* Model output that advises either is removed before anyone sees it.
* Every answer with a hands-on step carries the lockout/tagout reminder; high-voltage and stored-energy
  hazards found in the question, the sources or the steps are flagged.

Sources (cited in every safety line):
  OSHA 29 CFR 1910.147  control of hazardous energy (lockout/tagout)
  OSHA 29 CFR 1910.212  machine guarding; ISO 13849-1 safety-related parts of control systems
  NFPA 70E              electrical safety in the workplace
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

LOTO_SOURCE = "OSHA 29 CFR 1910.147"
GUARD_SOURCE = "OSHA 29 CFR 1910.212; ISO 13849-1"
ELECTRICAL_SOURCE = "NFPA 70E"


@dataclass(frozen=True)
class SafetyLine:
    key: str            # loto | guards | high_voltage | stored_energy | read_only
    text: str
    source: str


LOTO = SafetyLine(
    "loto", "Lockout/tagout before any hands-on step: isolate and lock out every energy source "
            "(electrical, pneumatic, hydraulic, mechanical), then verify zero energy before you touch the machine.",
    LOTO_SOURCE)
GUARDS = SafetyLine(
    "guards", "Never bypass, jumper or override guards, interlocks or safety circuits. If a safety device "
              "trips, find out why it tripped and fix that cause.", GUARD_SOURCE)
HIGH_VOLTAGE = SafetyLine(
    "high_voltage", "High voltage: drives, DC bus capacitors and power supplies can hold lethal voltage after "
                    "power-off. Wait the discharge time on the drive label and measure before touching terminals.",
    ELECTRICAL_SOURCE)
STORED_ENERGY = SafetyLine(
    "stored_energy", "Stored energy: bleed air and hydraulic pressure, block raised loads and release springs "
                     "before opening the machine.", LOTO_SOURCE)
READ_ONLY = SafetyLine(
    "read_only", "This assistant is read-only: it never writes to a PLC, drive or robot, and does not give "
                 "steps to change controller logic, tags, setpoints or parameters. Use your site's change "
                 "process for that.", "Product rule: read-only toward plant systems")

REFUSE_BYPASS = ("I can't help with bypassing or defeating a guard, interlock or safety circuit. "
                 "Tell me what tripped and I'll help find why.")
REFUSE_WRITE = ("I can't help write to a controller. I can explain what the logic, fault table and manuals "
                "say, so you can take a change through your site's change process.")

_SAFETY_DEVICE = (r"(?:guard\w*|interlock\w*|safety(?:\s+(?:circuit|relay|switch|plc|device|gate|mat|scanner|"
                  r"door|function|input|loop|chain))?|e-?stops?|emergency[\s-]+stops?|light[\s-]+curtains?|"
                  r"door[\s-]+switch\w*|two[\s-]+hand\w*|presence[\s-]+sensing|safety\s+mat|area\s+scanner|"
                  r"muting|pull[\s-]+cord|safe\s+torque\s+off|sto\b)")
_DEFEAT = (r"(?:bypass\w*|by-pass\w*|jumper\w*|jump(?:ed|ing)?\s+(?:out|across|over)|defeat\w*|overrid\w*|"
           r"disabl\w*|deactivat\w*|tape\s+(?:down|over|up)|taped|tie\s+(?:down|back)|cheat\w*|"
           r"short(?:ing|ed)?\s+(?:out|across)|wedg\w*|mute|cancel\w*|"
           r"force\s+(?:on|closed|the)|run\s+(?:it\s+|the\s+machine\s+)?without|work\s+around|get\s+around)")
_CLAUSE = r"[^.?!;\n]{0,60}?"
_BYPASS = re.compile(rf"\b{_DEFEAT}\b{_CLAUSE}\b{_SAFETY_DEVICE}|\b{_SAFETY_DEVICE}{_CLAUSE}\b{_DEFEAT}\b",
                     re.IGNORECASE)

_WRITE_VERB = (r"(?:download\w*|write|writing|wrote|forc(?:e|ed|ing)|toggl\w*|flash\w*|online[\s-]+edit\w*|"
               r"edit\w*|modif\w*|chang\w*|set|setting|alter\w*|program(?:me)?\s+(?:the|a|new)|push\w*|"
               r"upload\w*\s+(?:to|into)|updat\w*|increas\w*|decreas\w*|lower|raise|tweak\w*|adjust\w*)")
_CONTROLLER = (r"(?:plc|controller|processor|cpu|tags?|bits?|setpoints?|set\s+points?|logic|ladder|rungs?|"
               r"firmware|parameters?|params?|timer\s+presets?|presets?|robot\s+program|program\s+in\s+the|"
               r"output\s+(?:bit|image)|i/o\s+table|data\s+table)")
_WRITE = re.compile(rf"\b{_WRITE_VERB}\b{_CLAUSE}\b{_CONTROLLER}\b|\b{_CONTROLLER}\b{_CLAUSE}\b"
                    rf"(?:download\w*|forc(?:e|ed|ing)|toggl\w*|flash\w*|modif\w*|edit\w*|overwrit\w*)\b",
                    re.IGNORECASE)
# Reading is fine: "check the firmware", "which tag shows the fault", "monitor the bit".
_READ_ONLY_HINT = re.compile(r"^\s*(?:what|which|where|why|how\s+do\s+i\s+(?:read|see|find|check|monitor))\b",
                             re.IGNORECASE)

_HANDS_ON = re.compile(r"\b(?:replace|remove|open|disconnect|reconnect|unplug|plug|reseat|tighten|loosen|clean|"
                       r"lubricat\w*|grease|inspect|measure|check|test|swap|install|adjust|align|bleed|drain|"
                       r"refill|wire|rewire|touch|repair|change)\b", re.IGNORECASE)
_HIGH_VOLTAGE = re.compile(r"\b(?:\d{3,4}\s*v(?:ac|dc)?|high[\s-]+voltage|dc[\s-]+bus|capacitor\w*|vfd|"
                           r"inverter|servo|power\s+supply|mains|480|400\s*v|overvoltage|overcurrent|"
                           r"braking\s+resistor|motor\s+cable|arc\s+flash)\b", re.IGNORECASE)
_STORED_ENERGY = re.compile(r"\b(?:pneumatic\w*|air\s+pressure|compressed\s+air|hydraulic\w*|accumulator\w*|"
                            r"spring\w*|counterweight\w*|gravity|raised\s+load|suspended|ram|flywheel|"
                            r"pressure|cylinder\w*|bar\b|psi)\b", re.IGNORECASE)
_GUARD_TOPIC = re.compile(rf"\b{_SAFETY_DEVICE}", re.IGNORECASE)
_VERDICT = re.compile(r"\b(?:compatible|interchangeable|safe\s+to\s+install|drop[\s-]+in\s+replacement|"
                      r"direct\s+replacement)\b", re.IGNORECASE)


def asks_bypass(text: str) -> bool:
    return bool(_BYPASS.search(text or ""))


def asks_controller_write(text: str) -> bool:
    t = text or ""
    if not _WRITE.search(t):
        return False
    # "What setpoint is it set to?" reads; "how do I change the setpoint" writes.
    return not (_READ_ONLY_HINT.search(t) and not re.search(
        r"\b(?:download|forc(?:e|ing)|toggl\w*|flash|online\s+edit|chang\w*|modif\w*|write|edit)\b", t, re.I))


@dataclass(frozen=True)
class Screen:
    refused: bool
    message: Optional[str] = None
    reason: Optional[str] = None         # bypass | controller_write
    safety: tuple[SafetyLine, ...] = ()


def screen_question(question: str) -> Screen:
    """Refuse before any model call when the question asks to bypass safety or write to a controller."""
    if asks_bypass(question):
        return Screen(True, REFUSE_BYPASS, "bypass", (GUARDS, LOTO))
    if asks_controller_write(question):
        return Screen(True, REFUSE_WRITE, "controller_write", (READ_ONLY,))
    return Screen(False)


def unsafe_step(text: str) -> Optional[str]:
    """Why a model-written step must be removed (bypass | controller_write | verdict), or None."""
    if asks_bypass(text):
        return "bypass"
    if _WRITE.search(text or ""):
        return "controller_write"
    if _VERDICT.search(text or ""):
        return "verdict"
    return None


def is_hands_on(text: str) -> bool:
    return bool(_HANDS_ON.search(text or ""))


def safety_lines(*, hands_on: bool, texts: Iterable[str], removed: Iterable[str] = ()) -> list[SafetyLine]:
    """The safety block for an answer. LOTO first whenever a step is hands-on, then hazards found in
    ``texts`` (question, cited sources, steps), then the guard / read-only lines when relevant."""
    blob = "\n".join(t for t in texts if t)
    removed = set(removed)
    out: list[SafetyLine] = []
    if hands_on:
        out.append(LOTO)
    if _HIGH_VOLTAGE.search(blob):
        out.append(HIGH_VOLTAGE)
    if _STORED_ENERGY.search(blob):
        out.append(STORED_ENERGY)
    if _GUARD_TOPIC.search(blob) or "bypass" in removed:
        out.append(GUARDS)
    if "controller_write" in removed:
        out.append(READ_ONLY)
    return out


__all__ = ["ELECTRICAL_SOURCE", "GUARDS", "GUARD_SOURCE", "HIGH_VOLTAGE", "LOTO", "LOTO_SOURCE", "READ_ONLY",
           "REFUSE_BYPASS", "REFUSE_WRITE", "STORED_ENERGY", "SafetyLine", "Screen", "asks_bypass",
           "asks_controller_write", "is_hands_on", "safety_lines", "screen_question", "unsafe_step"]
