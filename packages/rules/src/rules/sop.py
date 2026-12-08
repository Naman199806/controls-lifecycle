"""Deterministic rules for SOPs, one-point lessons and the skills matrix (brief 95).

* The document shape (pydantic): hazards, PPE, tools, parts, ordered steps (prepare, isolate, hands-on,
  inspect, restore, verify), cautions; a one-point lesson (OPL) adds one key point and one picture.
* ``check_sop``: whether a document may go to review and be approved. It may not without hazards listed,
  without PPE, (SOP) without tools or a verification step after the work, with a hands-on step before the
  lock-out / tag-out (isolation) step, or with any text that bypasses a guard, interlock or safety device or
  writes to a controller. A missing "restore" step is a warning.
* The skills matrix: skills derived from a line's machines and fault codes, levels 0-4 (aware to can teach),
  a *proposed* level from evidence (incidents fixed, SOP sign-offs, training others) that is never applied
  by itself, and gaps per shift (nobody, or only one person, at "can fix" level).

AI drafts SOP text elsewhere (ai.features.sop); nothing here calls a model, reads the clock or does I/O, and
nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

POLICY_VERSION = "sop-1.0"
SOURCE = ("Lockout / tagout before servicing: OSHA 29 CFR 1910.147 and ANSI/ASSP Z244.1-2016. PPE assessment: "
          "OSHA 29 CFR 1910.132. Hazards identified before the task: ISO 12100:2010. Guards and interlocks are "
          "never defeated: ISO 14119:2013 and OSHA 29 CFR 1910.212. One-point lessons: JIPM / S. Nakajima, "
          "Introduction to TPM (1988). Skill levels 0-4: TWI Job Instruction training timetable.")

SopKind = Literal["sop", "opl"]
StepKind = Literal["prepare", "isolate", "hands_on", "inspect", "restore", "verify"]
STEP_KINDS: tuple[str, ...] = ("prepare", "isolate", "hands_on", "inspect", "restore", "verify")
STEP_LABELS = {"prepare": "Prepare", "isolate": "Isolate (LOTO)", "hands_on": "Hands-on work",
               "inspect": "Inspect", "restore": "Restore", "verify": "Verify"}
HazardKind = Literal["electrical", "mechanical", "pinch", "crush", "cut", "pneumatic", "hydraulic", "stored_energy",
                     "thermal", "chemical", "fall", "noise", "other"]
HAZARD_KINDS: tuple[str, ...] = ("electrical", "mechanical", "pinch", "crush", "cut", "pneumatic", "hydraulic",
                                 "stored_energy", "thermal", "chemical", "fall", "noise", "other")
LEVELS: dict[int, str] = {0: "Aware", 1: "Can do with help", 2: "Can do alone", 3: "Can troubleshoot",
                          4: "Can teach"}
FIX_LEVEL = 2                 # "can fix it alone": the level that counts for shift coverage
MAX_OPL_STEPS = 5
MAX_OPL_KEY_POINT = 400
MAX_STEPS = 60
MAX_ITEMS = 30


class SopInputError(ValueError):
    """An input these rules cannot use. The API answers 422."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.field = field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- the document ---------------------------------------------------------------------------------

class PhotoRef(_M):
    """A photo from an incident timeline (brief 88): served at /incidents/{incident_id}/photos/{event_id}."""
    incident_id: str = Field(min_length=1, max_length=64)
    event_id: str = Field(min_length=1, max_length=64)
    caption: str = Field(default="", max_length=300)


class Hazard(_M):
    kind: HazardKind
    text: str = Field(min_length=1, max_length=500)
    cites: list[str] = Field(default_factory=list, max_length=20)


class PartLine(_M):
    catalog: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    qty: int = Field(default=1, ge=1, le=10000)
    cites: list[str] = Field(default_factory=list, max_length=20)


class Step(_M):
    id: str = Field(min_length=1, max_length=64)
    kind: StepKind
    text: str = Field(min_length=1, max_length=1000)
    caution: str = Field(default="", max_length=500)
    photo: Optional[PhotoRef] = None
    cites: list[str] = Field(default_factory=list, max_length=20)


class SopDoc(_M):
    kind: SopKind
    hazards: list[Hazard] = Field(default_factory=list, max_length=MAX_ITEMS)
    ppe: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    tools: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    parts: list[PartLine] = Field(default_factory=list, max_length=MAX_ITEMS)
    steps: list[Step] = Field(default_factory=list, max_length=MAX_STEPS)
    cautions: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    key_point: str = Field(default="", max_length=MAX_OPL_KEY_POINT)     # OPL: the one thing to remember
    photo: Optional[PhotoRef] = None                                     # OPL: the one picture

    def texts(self) -> list[tuple[str, str]]:
        """Every free text with where it sits, for the safety screen."""
        out = [(f"hazards[{i}]", h.text) for i, h in enumerate(self.hazards)]
        out += [(f"ppe[{i}]", t) for i, t in enumerate(self.ppe)]
        out += [(f"tools[{i}]", t) for i, t in enumerate(self.tools)]
        out += [(f"cautions[{i}]", t) for i, t in enumerate(self.cautions)]
        for i, s in enumerate(self.steps):
            out += [(f"steps[{i}]", s.text), (f"steps[{i}].caution", s.caution)]
        out.append(("key_point", self.key_point))
        return [(k, v) for k, v in out if v]


def empty_doc(kind: str) -> SopDoc:
    if kind not in ("sop", "opl"):
        raise SopInputError(f"kind must be sop or opl, not {kind!r}", field="kind")
    return SopDoc(kind=kind)  # type: ignore[arg-type]


# ---- safety screen ----------------------------------------------------------------------------------

_DEVICE = r"(guard\w*|interlock\w*|light[- ]curtain\w*|safety\w*|e-?stop\w*|emergency stop|door switch\w*|scanner\w*|" \
          r"two[- ]hand control\w*|safety relay\w*|presence sensing)"
_BYPASS = re.compile(
    r"\b(bypass\w*|jumper\w*|defeat\w*|cheat(er)? key|"
    rf"(disabl\w*|overrid\w*|mut\w*|block\w*|tap\w*|tie\w*|wedg\w*|remov\w*)\s+(out\s+)?(the\s+|a\s+)?(\w+\s+)?{_DEVICE})",
    re.I)
_RESTORE_OK = re.compile(r"\b(refit|reinstall|put back|close|replace|restore)\w*\b[^.]{0,20}\bguard", re.I)
_CONTROLLER = re.compile(r"\b((download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)"
                         r"|online edit\w*|edit\w* the (plc|robot) program|force\w* (an? |the )?(input|output|i/o|bit|tag)s?)",
                         re.I)


def bypasses_safety(text: str) -> bool:
    """True when the text tells someone to bypass, jumper, defeat, mute, override, disable or tape a guard,
    interlock or safety device. "Remove the guard" only counts outside an isolation context (see check_sop)."""
    for m in _BYPASS.finditer(text or ""):
        word = m.group(0).lower()
        if word.startswith("remov"):
            continue                       # removing a guard under LOTO is normal work; judged per step
        return True
    return False


def writes_controller(text: str) -> bool:
    return bool(_CONTROLLER.search(text or ""))


# ---- the check ------------------------------------------------------------------------------------

class SopRuleIssue(_M):
    code: str
    message: str
    field: Optional[str] = None
    blocking: bool = True


class SopRuleCheckResult(_M):
    ready: bool
    issues: list[SopRuleIssue]
    policy_version: str = POLICY_VERSION
    source: str = SOURCE


def _blank(v: Optional[str]) -> bool:
    return not (v or "").strip()


def check_sop(doc: SopDoc) -> SopRuleCheckResult:
    """Whether the SOP / OPL may go to review and be approved, with every reason it may not."""
    issues: list[SopRuleIssue] = []

    def add(code: str, message: str, field: Optional[str] = None, blocking: bool = True) -> None:
        issues.append(SopRuleIssue(code=code, message=message, field=field, blocking=blocking))

    if not any(not _blank(h.text) for h in doc.hazards):
        add("no_hazards", "List the hazards of this task before it can be approved", "hazards")
    if not any(not _blank(p) for p in doc.ppe):
        add("no_ppe", "List the PPE needed for this task", "ppe")
    steps = doc.steps
    seen: set[str] = set()
    for i, s in enumerate(steps):
        if s.id in seen:
            add("duplicate_step_id", f"Two steps share the id {s.id}", f"steps[{i}]")
        seen.add(s.id)
    hands = [i for i, s in enumerate(steps) if s.kind == "hands_on"]
    isolate = [i for i, s in enumerate(steps) if s.kind == "isolate"]
    verify = [i for i, s in enumerate(steps) if s.kind == "verify"]

    if doc.kind == "sop":
        if not steps:
            add("no_steps", "Add the steps", "steps")
        if not any(not _blank(t) for t in doc.tools):
            add("no_tools", "List the tools needed for this task", "tools")
    else:
        if _blank(doc.key_point):
            add("no_key_point", "A one-point lesson needs its one key point", "key_point")
        if len(steps) > MAX_OPL_STEPS:
            add("opl_too_long", f"A one-point lesson fits one page: at most {MAX_OPL_STEPS} steps; make it an SOP",
                "steps")

    if hands:
        if not isolate:
            add("no_loto", "Hands-on work needs a lock-out / tag-out (isolate) step first", "steps")
        else:
            for i in hands:
                if i < isolate[0]:
                    add("hands_on_before_loto", f"Step {i + 1} is hands-on work before the lock-out / tag-out step",
                        f"steps[{i}]")
    if (doc.kind == "sop" and steps) or hands:
        if not verify:
            add("no_verification", "Add a verification step: how you know the fix works and the machine is safe",
                "steps")
        elif hands and max(verify) < max(hands):
            add("verification_before_work", "The verification step must come after the hands-on work",
                f"steps[{max(verify)}]")
    if isolate and hands and not any(s.kind == "restore" for s in steps[max(hands):]):
        add("no_restore", "Add a restore step: remove locks, refit guards, return to service", "steps", blocking=False)

    for where, text in doc.texts():
        if bypasses_safety(text):
            add("bypasses_safety", "Never bypass, jumper, mute, override or disable a guard, interlock or safety "
                                   f"device: rewrite \"{text[:60]}\"", where)
        elif where.startswith("steps[") and re.search(r"\bremov\w*\s+(the\s+)?(\w+\s+)?guard", text, re.I) \
                and not _RESTORE_OK.search(text):
            idx = int(where[6:where.index("]")])
            if not isolate or idx < isolate[0]:
                add("bypasses_safety", f"Step {idx + 1} removes a guard before the lock-out / tag-out step", where)
        if writes_controller(text):
            add("writes_controller", "This system is read-only toward the plant: a procedure here never writes or "
                                     f"forces anything in a controller (\"{text[:60]}\")", where)
    return SopRuleCheckResult(ready=not any(i.blocking for i in issues), issues=issues)


def layout() -> dict:
    """What the editor offers: step and hazard kinds, skill levels, policy and sources."""
    return {"step_kinds": [{"key": k, "label": STEP_LABELS[k]} for k in STEP_KINDS],
            "hazard_kinds": list(HAZARD_KINDS),
            "levels": [{"level": k, "label": v} for k, v in LEVELS.items()],
            "fix_level": FIX_LEVEL, "max_opl_steps": MAX_OPL_STEPS,
            "policy_version": POLICY_VERSION, "source": SOURCE}


# ---- skills matrix --------------------------------------------------------------------------------

class MachineRef(_M):
    id: str
    name: str


class FaultRef(_M):
    machine_id: str
    code: str = Field(min_length=1, max_length=100)
    label: str = Field(default="", max_length=200)


class SkillDef(_M):
    key: str
    name: str
    kind: Literal["machine", "fault_code"]
    machine_id: str
    fault_code: Optional[str] = None


def code_key(code: str) -> str:
    return re.sub(r"\s+", " ", (code or "").strip()).upper()


def derive_skills(machines: Sequence[MachineRef], faults: Sequence[FaultRef]) -> list[SkillDef]:
    """One skill per machine (run, reset and fix) and one per distinct fault code of that machine, in machine
    order. Fault codes of machines not on the line are ignored."""
    out: list[SkillDef] = []
    for m in machines:
        out.append(SkillDef(key=f"machine:{m.id}", name=f"{m.name} · run, reset and fix", kind="machine",
                            machine_id=m.id))
        seen: set[str] = set()
        for f in faults:
            k = code_key(f.code)
            if f.machine_id != m.id or not k or k in seen:
                continue
            seen.add(k)
            label = f" ({f.label.strip()})" if f.label.strip() else ""
            out.append(SkillDef(key=f"fault:{m.id}:{k}", name=f"{m.name} · fault {k}{label}", kind="fault_code",
                                machine_id=m.id, fault_code=k))
    return out


EvidenceKind = Literal["incident_fixed", "incident_assisted", "sop_signoff", "trained_other"]


class SkillEvidence(_M):
    kind: EvidenceKind
    ref: str = Field(max_length=200)
    label: str = Field(default="", max_length=300)
    at: Optional[datetime] = None


class Proposal(_M):
    level: int = Field(ge=0, le=4)
    reasons: list[str]


def propose_level(evidence: Sequence[SkillEvidence]) -> Proposal:
    """The level the evidence supports. A proposal for a supervisor to confirm; never applied by itself.
    1: helped on an incident. 2: fixed one alone or signed off on the SOP. 3: three fixes and a sign-off.
    4: level 3 and has trained someone else (signed them off as trainer)."""
    def distinct(kind: str) -> set[str]:
        return {e.ref for e in evidence if e.kind == kind}

    fixed, assisted, signed, trained = (distinct(k) for k in
                                        ("incident_fixed", "incident_assisted", "sop_signoff", "trained_other"))
    reasons: list[str] = []
    if fixed:
        reasons.append(f"fixed {len(fixed)} incident{'s' if len(fixed) != 1 else ''}")
    if assisted:
        reasons.append(f"helped on {len(assisted)} incident{'s' if len(assisted) != 1 else ''}")
    if signed:
        reasons.append(f"signed off on {len(signed)} SOP{'s' if len(signed) != 1 else ''}")
    if trained:
        reasons.append(f"trained {len(trained)} other{'s' if len(trained) != 1 else ''}")
    level = 0
    if assisted:
        level = 1
    if fixed or signed:
        level = 2
    if len(fixed) >= 3 and signed:
        level = 3
    if level == 3 and trained:
        level = 4
    return Proposal(level=level, reasons=reasons)


class PersonRef(_M):
    id: str
    name: str
    shift: str = Field(default="", max_length=40)


class LevelRef(_M):
    person_id: str
    skill_key: str
    level: int = Field(ge=0, le=4)


class Cell(_M):
    person_id: str
    skill_key: str
    level: int
    label: str
    proposed_level: Optional[int] = None          # only when the evidence supports more than the confirmed level
    reasons: list[str] = Field(default_factory=list)
    evidence: list[SkillEvidence] = Field(default_factory=list)


class Gap(_M):
    skill_key: str
    skill_name: str
    shift: str
    severity: Literal["nobody", "single"]
    best_level: int
    people: list[str]
    message: str


class Matrix(_M):
    skills: list[SkillDef]
    people: list[PersonRef]
    shifts: list[str]
    cells: list[Cell]
    gaps: list[Gap]
    min_level: int
    levels: dict[int, str] = Field(default_factory=lambda: dict(LEVELS))
    policy_version: str = POLICY_VERSION
    source: str = SOURCE

    def cell(self, person_id: str, skill_key: str) -> Cell:
        for c in self.cells:
            if c.person_id == person_id and c.skill_key == skill_key:
                return c
        raise KeyError((person_id, skill_key))


def skills_matrix(skills: Sequence[SkillDef], people: Sequence[PersonRef], levels: Sequence[LevelRef], *,
                  evidence: Optional[dict[tuple[str, str], list[SkillEvidence]]] = None,
                  min_level: int = FIX_LEVEL) -> Matrix:
    """Confirmed levels per person and skill (0 when none), the level the evidence proposes when it is higher,
    and the gaps: per shift, a skill nobody can do at ``min_level`` (or only one person can)."""
    if not 1 <= min_level <= 4:
        raise SopInputError("min_level must be 1 to 4", field="min_level")
    evidence = evidence or {}
    confirmed = {(lv.person_id, lv.skill_key): lv.level for lv in levels}
    cells: list[Cell] = []
    for p in people:
        for s in skills:
            lv = confirmed.get((p.id, s.key), 0)
            ev = list(evidence.get((p.id, s.key), []))
            prop = propose_level(ev)
            cells.append(Cell(person_id=p.id, skill_key=s.key, level=lv, label=LEVELS[lv],
                              proposed_level=prop.level if prop.level > lv else None,
                              reasons=prop.reasons, evidence=ev))
    shifts = sorted({p.shift for p in people if p.shift})
    by_cell = {(c.person_id, c.skill_key): c for c in cells}
    gaps: list[Gap] = []
    for s in skills:
        for sh in shifts:
            crew = [p for p in people if p.shift == sh]
            able = [p for p in crew if by_cell[(p.id, s.key)].level >= min_level]
            best = max((by_cell[(p.id, s.key)].level for p in crew), default=0)
            if len(able) >= 2:
                continue
            sev: Literal["nobody", "single"] = "nobody" if not able else "single"
            msg = (f"Nobody on the {sh} shift can do \"{s.name}\" alone" if sev == "nobody"
                   else f"Only {able[0].name} on the {sh} shift can do \"{s.name}\" alone")
            gaps.append(Gap(skill_key=s.key, skill_name=s.name, shift=sh, severity=sev, best_level=best,
                            people=[p.name for p in able], message=msg))
    gaps.sort(key=lambda g: (g.severity != "nobody", g.shift, g.skill_name))
    return Matrix(skills=list(skills), people=list(people), shifts=shifts, cells=cells, gaps=gaps,
                  min_level=min_level)


__all__ = [
    "FIX_LEVEL", "HAZARD_KINDS", "LEVELS", "MAX_OPL_STEPS", "POLICY_VERSION", "SOURCE", "STEP_KINDS", "STEP_LABELS",
    "Cell", "SopRuleCheckResult", "FaultRef", "Gap", "Hazard", "SopRuleIssue", "LevelRef", "MachineRef", "Matrix", "PartLine",
    "PersonRef", "PhotoRef", "Proposal", "SkillDef", "SkillEvidence", "SopDoc", "SopInputError", "Step",
    "bypasses_safety", "check_sop", "code_key", "derive_skills", "empty_doc", "layout", "propose_level",
    "skills_matrix", "writes_controller",
]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
CheckResult = SopRuleCheckResult
Issue = SopRuleIssue
