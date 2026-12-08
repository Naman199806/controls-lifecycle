"""What changed between two PLC program versions (brief 97): program, routine, rung, tag and module level.

Input: two Rockwell L5X exports of the same controller (path, XML string or bytes). Built on
``logic_trace.build_logic_index`` (rungs, ST lines, tags) and ``rockwell_logic`` (modules). Output: a
``LogicDiff`` with

* ``rungs``: added / removed / changed rungs and ST lines with the before and after text and comment, matched
  per routine on the rung text (so an inserted rung does not make every later rung "changed");
* ``tags``: added / removed tags, changed timer/counter presets, setpoints, alias targets (I/O), data types;
* ``modules``: I/O configuration changes (module added / removed, catalog, firmware, slot, address, keying,
  inhibited);
* ``alarms``: alarm bits a rung writes in one version and not in the other (tags whose name or type says
  alarm/fault);
* ``structure``: programs, routines, AOIs and tasks added or removed.

Noise filters (on by default, counted in ``noise`` and kept in the lists with ``noise=True``): comment-only
edits, rungs that only moved (reorder), and runtime values in the export (timer ACC/DN bits, values of tags the
logic itself writes). Deterministic text analysis: no LLM, no network. Read-only: it reads exported files and
never talks to a controller. L5X files are untrusted: parsed with defusedxml only.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from defusedxml import ElementTree as ET

from parser.formats.logic_trace import COILS, DESTINATIONS, LogicIndex, RungInfo, build_logic_index
from parser.formats.rockwell_l5x import L5XParseError
from parser.formats.rockwell_logic import _load

MAX_RUNG_CHANGES = 2000
MAX_TAG_CHANGES = 2000
PAIR_SIMILARITY = 0.5            # a removed and an added rung at the same place are "changed" when this similar
RUNTIME_MEMBERS = frozenset({"ACC", "EN", "TT", "DN", "CU", "CD", "OV", "UN", "ER", "FD", "IN", "POS"})
TIMER_TYPES = frozenset({"TIMER", "COUNTER", "FBD_TIMER", "FBD_COUNTER", "CONTROL"})
ALARM_TYPES = frozenset({"ALARM_DIGITAL", "ALARM_ANALOG"})
_ALARM_NAME = re.compile(r"(?:^|_|\b)(alarm|alm|fault|flt)(?:$|_|\b|\[|\d)", re.IGNORECASE)
_IO_ADDR = re.compile(r"^[A-Za-z_]\w*(?::\d+)?:[IOC](?:\.|\[|$)")
_ST_COMMENT = re.compile(r"\(\*.*?\*\)|//.*$", re.DOTALL)
_TOKEN = re.compile(r"[A-Za-z_][\w.:\[\]]*|\d+(?:\.\d+)?|:=|<>|<=|>=|[-+*/<>=]")
_MODULE_FIELDS = ("catalog_number", "series", "vendor", "firmware", "parent", "slot", "address", "keying",
                  "inhibited")

# ---- result types ---------------------------------------------------------------------------------

@dataclass
class RungChange:
    program: str
    routine: str
    kind: str                         # "rung" (RLL) or "line" (ST)
    change: str                       # added | removed | changed | comment | moved
    before_number: Optional[int] = None
    after_number: Optional[int] = None
    before_text: Optional[str] = None
    after_text: Optional[str] = None
    before_comment: Optional[str] = None
    after_comment: Optional[str] = None
    noise: bool = False
    alarm_related: bool = False

    @property
    def citation(self) -> str:
        where = f"{self.program}/{self.routine} {self.kind}"
        if self.change == "removed":
            return f"{where} {self.before_number} (removed)"
        if self.change == "moved" and self.before_number != self.after_number:
            return f"{where} {self.after_number} (was {self.before_number})"
        return f"{where} {self.after_number}"

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "citation": self.citation}


@dataclass
class TagChange:
    scope: str                        # "controller" or the program name
    name: str
    change: str                       # added | removed | changed
    field: str                        # tag | value | <member> (PRE ...) | alias_for | data_type | description
    category: str                     # preset | setpoint | io | alarm | type | tag | comment | runtime
    before: Optional[str] = None
    after: Optional[str] = None
    data_type: Optional[str] = None
    noise: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ModuleChange:
    name: str
    change: str                       # added | removed | changed
    fields: dict[str, list[Any]] = field(default_factory=dict)   # field -> [before, after]
    before: Optional[dict[str, Any]] = None
    after: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AlarmChange:
    operand: str                      # the alarm bit / tag as written, e.g. "Alarm[14]"
    change: str                       # added | removed (written by the logic in one version only)
    citations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StructureChange:
    kind: str                         # program | routine | aoi | task
    name: str
    change: str                       # added | removed

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LogicDiff:
    controller_before: str
    controller_after: str
    rungs: list[RungChange] = field(default_factory=list)
    tags: list[TagChange] = field(default_factory=list)
    modules: list[ModuleChange] = field(default_factory=list)
    alarms: list[AlarmChange] = field(default_factory=list)
    structure: list[StructureChange] = field(default_factory=list)
    noise: dict[str, int] = field(default_factory=dict)
    totals: dict[str, int] = field(default_factory=dict)          # rung counts before the cap
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not any(not r.noise for r in self.rungs) and not any(not t.noise for t in self.tags) \
            and not self.modules and not self.alarms and not self.structure

    def counts(self) -> dict[str, int]:
        tags = [t for t in self.tags if not t.noise]
        out = {
            "rungs_added": self.totals.get("added", 0),
            "rungs_removed": self.totals.get("removed", 0),
            "rungs_changed": self.totals.get("changed", 0),
            "tags_changed": len(tags),
            "presets_changed": sum(t.category == "preset" for t in tags),
            "setpoints_changed": sum(t.category == "setpoint" for t in tags),
            "io_changed": sum(t.category == "io" for t in tags) + len(self.modules),
            "modules_changed": len(self.modules),
            "alarm_bits_changed": len(self.alarms),
            "structure_changed": len(self.structure),
        }
        return out

    def to_dict(self, *, include_noise: bool = False) -> dict[str, Any]:
        return {
            "controller_before": self.controller_before,
            "controller_after": self.controller_after,
            "counts": self.counts(),
            "noise": dict(self.noise),
            "truncated": self.truncated,
            "rungs": [r.to_dict() for r in self.rungs if include_noise or not r.noise],
            "tags": [t.to_dict() for t in self.tags if include_noise or not t.noise],
            "modules": [m.to_dict() for m in self.modules],
            "alarms": [a.to_dict() for a in self.alarms],
            "structure": [s.to_dict() for s in self.structure],
            "warnings": list(self.warnings[:50]),
        }


# ---- helpers --------------------------------------------------------------------------------------

def normalize_rung(text: Optional[str]) -> str:
    """Rung text without whitespace or line-ending differences (what the controller executes)."""
    return re.sub(r"\s+", "", text or "")


def _norm(r: RungInfo) -> str:
    if r.kind == "line":
        return re.sub(r"\s+", " ", _ST_COMMENT.sub(" ", r.text or "")).strip()
    return normalize_rung(r.text)


def _tokens(norm: str) -> list[str]:
    """Instruction names, operands and operators: what "similar enough to be the same rung, edited" compares."""
    return _TOKEN.findall(norm)


def _comment(r: RungInfo) -> Optional[str]:
    return re.sub(r"\s+", " ", r.comment).strip() if r.comment else None


def _is_alarm_name(name: str) -> bool:
    return bool(_ALARM_NAME.search(name or ""))


def _base(operand: str) -> str:
    m = re.match(r"[A-Za-z_]\w*", operand or "")
    return m.group(0) if m else (operand or "")


def _written(r: RungInfo) -> list[str]:
    """Operands a rung / ST line writes (coil, destination or ST assignment target)."""
    out: list[str] = []
    if r.kind == "rung":
        for ins in r.instructions():
            if ins.mnemonic in COILS and ins.operands:
                out.append(ins.operands[0])
            elif ins.mnemonic in DESTINATIONS and len(ins.operands) > DESTINATIONS[ins.mnemonic]:
                out.append(ins.operands[DESTINATIONS[ins.mnemonic]])
    elif r.st_target:
        out.append(r.st_target)
    return [re.sub(r"\s+", "", o) for o in out if o and o != "?"]


def _index(src: Any) -> tuple[LogicIndex, bytes]:
    if isinstance(src, LogicIndex):
        raise TypeError("pass the L5X source (path, XML text or bytes); tag values are read from the file")
    raw = _load(src)
    return build_logic_index(raw), raw


# ---- tag values -----------------------------------------------------------------------------------

def _flatten(el, prefix: str, out: dict[str, str]) -> None:
    for ch in list(el):
        tag = ch.tag
        if tag == "DataValueMember":
            out[prefix + ch.get("Name", "")] = ch.get("Value", "")
        elif tag == "StructureMember":
            _flatten(ch, prefix + ch.get("Name", "") + ".", out)
        elif tag == "ArrayMember":
            _flatten(ch, prefix + ch.get("Name", ""), out)
        elif tag == "Element":
            idx = ch.get("Index", "")
            if ch.get("Value") is not None:
                out[(prefix.rstrip(".") or "") + idx] = ch.get("Value", "")
            else:
                _flatten(ch, (prefix.rstrip(".") or "") + idx + ".", out)
        elif tag in ("Structure", "Array"):
            _flatten(ch, prefix, out)


def _tag_values(raw: bytes) -> dict[tuple[str, str], dict[str, str]]:
    """(scope, tag name casefold) -> {member: value} from the Decorated data of every tag."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:  # type: ignore[attr-defined]
        raise L5XParseError(f"Not valid XML: {exc}") from exc
    ctrl = root.find("Controller")
    out: dict[tuple[str, str], dict[str, str]] = {}

    def read(container, scope: str) -> None:
        tags = container.find("Tags") if container is not None else None
        if tags is None:
            return
        for t in tags.findall("Tag"):
            vals: dict[str, str] = {}
            for data in t.findall("Data"):
                if data.get("Format") != "Decorated":
                    continue
                dv = data.find("DataValue")
                if dv is not None:
                    vals["value"] = dv.get("Value", "")
                _flatten(data, "", vals)
            out[(scope, t.get("Name", "").casefold())] = vals

    read(ctrl, "controller")
    for p in ctrl.findall("./Programs/Program") if ctrl is not None else []:
        read(p, p.get("Name", ""))
    return out


def _same_number(a: Optional[str], b: Optional[str]) -> bool:
    try:
        return float(a) == float(b)                     # "15" vs "15.0" exported by different versions
    except (TypeError, ValueError):
        return a == b


# ---- the diff -------------------------------------------------------------------------------------

class _Differ:
    def __init__(self, old: LogicIndex, new: LogicIndex, old_vals, new_vals, *, ignore_comments: bool,
                 ignore_reorder: bool, max_rungs: int):
        self.old, self.new = old, new
        self.old_vals, self.new_vals = old_vals, new_vals
        self.ignore_comments, self.ignore_reorder = ignore_comments, ignore_reorder
        self.max_rungs = max_rungs
        self.d = LogicDiff(controller_before=old.controller_name, controller_after=new.controller_name)
        self.alarm_tags = self._alarm_tags(old) | self._alarm_tags(new)

    @staticmethod
    def _alarm_tags(ix: LogicIndex) -> set[str]:
        return {t.name.casefold() for t in ix.all_tags()
                if (t.data_type or "").upper() in ALARM_TYPES or _is_alarm_name(t.name)}

    def _is_alarm_operand(self, operand: str) -> bool:
        return _base(operand).casefold() in self.alarm_tags or _is_alarm_name(_base(operand))

    def _noise(self, key: str, n: int = 1) -> None:
        self.d.noise[key] = self.d.noise.get(key, 0) + n

    def _add_rung(self, rc: RungChange) -> None:
        if rc.change in ("added", "removed", "changed"):
            self.d.totals[rc.change] = self.d.totals.get(rc.change, 0) + 1
        if len(self.d.rungs) >= self.max_rungs:
            self.d.truncated = True
            return
        self.d.rungs.append(rc)

    def _rc(self, change: str, a: Optional[RungInfo], b: Optional[RungInfo]) -> RungChange:
        ref = b or a
        rc = RungChange(ref.program, ref.routine, ref.kind, change,
                        before_number=a.number if a else None, after_number=b.number if b else None,
                        before_text=a.text if a else None, after_text=b.text if b else None,
                        before_comment=_comment(a) if a else None, after_comment=_comment(b) if b else None)
        written = (_written(a) if a else []) + (_written(b) if b else [])
        rc.alarm_related = any(self._is_alarm_operand(o) for o in written)
        return rc

    # -- rungs --
    def routines(self) -> None:
        def group(ix: LogicIndex) -> dict[tuple[str, str, str], list[RungInfo]]:
            out: dict[tuple[str, str, str], list[RungInfo]] = {}
            for r in ix.rungs:
                out.setdefault((r.program.casefold(), r.routine.casefold(), r.kind), []).append(r)
            return out

        old_g, new_g = group(self.old), group(self.new)
        for key in list(dict.fromkeys([*old_g, *new_g])):
            self.routine(old_g.get(key, []), new_g.get(key, []))

    def routine(self, a: list[RungInfo], b: list[RungInfo]) -> None:
        an, bn = [_norm(r) for r in a], [_norm(r) for r in b]
        sm = difflib.SequenceMatcher(None, an, bn, autojunk=False)
        blocks: list[tuple[list[int], list[int]]] = []
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                for i, j in zip(range(i1, i2), range(j1, j2)):
                    if _comment(a[i]) != _comment(b[j]):
                        rc = self._rc("comment", a[i], b[j])
                        rc.alarm_related = False
                        rc.noise = self.ignore_comments
                        if rc.noise:
                            self._noise("comment_only")
                        self._add_rung(rc)
            else:
                blocks.append((list(range(i1, i2)), list(range(j1, j2))))
        # moved: identical text removed in one place and added in another (same routine)
        free_new: dict[str, list[int]] = {}
        for _, js in blocks:
            for j in js:
                free_new.setdefault(bn[j], []).append(j)
        moved_old: dict[int, int] = {}
        for is_, _ in blocks:
            for i in is_:
                if free_new.get(an[i]):
                    moved_old[i] = free_new[an[i]].pop(0)
        moved_new = set(moved_old.values())
        for i, j in sorted(moved_old.items(), key=lambda x: x[1]):
            rc = self._rc("moved", a[i], b[j])
            rc.alarm_related = False
            rc.noise = self.ignore_reorder
            if rc.noise:
                self._noise("reordered")
            self._add_rung(rc)
        for is_, js in blocks:
            olds = [i for i in is_ if i not in moved_old]
            news = [j for j in js if j not in moved_new]
            while olds and news:
                i, j = olds[0], news[0]
                ratio = difflib.SequenceMatcher(None, _tokens(an[i]), _tokens(bn[j]), autojunk=False).ratio()
                if ratio >= PAIR_SIMILARITY:
                    self._add_rung(self._rc("changed", a[i], b[j]))
                    olds.pop(0)
                    news.pop(0)
                else:
                    self._add_rung(self._rc("removed", a[i], None))
                    olds.pop(0)
            for i in olds:
                self._add_rung(self._rc("removed", a[i], None))
            for j in news:
                self._add_rung(self._rc("added", None, b[j]))

    # -- alarm bits --
    def alarms(self) -> None:
        def writes(ix: LogicIndex) -> dict[str, tuple[str, list[str]]]:
            out: dict[str, tuple[str, list[str]]] = {}
            for r in ix.rungs:
                for o in _written(r):
                    if self._is_alarm_operand(o):
                        key = o.casefold()
                        shown, cites = out.setdefault(key, (o, []))
                        if r.citation not in cites:
                            cites.append(r.citation)
            return out

        before, after = writes(self.old), writes(self.new)
        for key, (op, cites) in before.items():
            if key not in after:
                self.d.alarms.append(AlarmChange(op, "removed", [f"{c} (before)" for c in cites][:10]))
        for key, (op, cites) in after.items():
            if key not in before:
                self.d.alarms.append(AlarmChange(op, "added", cites[:10]))

    # -- tags --
    def tags(self) -> None:
        def all_tags(ix: LogicIndex):
            out = {("controller", k): t for k, t in ix.controller_tags.items()}
            for p, tags in ix.program_tags.items():
                out.update({(p, k): t for k, t in tags.items()})
            return out

        written_new = {_base(o).casefold() for r in self.new.rungs for o in _written(r)}
        written_old = {_base(o).casefold() for r in self.old.rungs for o in _written(r)}
        written = written_new | written_old
        old_t, new_t = all_tags(self.old), all_tags(self.new)
        out: list[TagChange] = []
        for key in dict.fromkeys([*old_t, *new_t]):
            a, b = old_t.get(key), new_t.get(key)
            scope = key[0]
            if a is None or b is None:
                t = a or b
                cat = "alarm" if t.name.casefold() in self.alarm_tags else (
                    "io" if t.alias_for and _IO_ADDR.match(t.alias_for) else "tag")
                out.append(TagChange(scope, t.name, "removed" if b is None else "added", "tag", cat,
                                     before=(a.alias_for or a.data_type) if a else None,
                                     after=(b.alias_for or b.data_type) if b else None, data_type=t.data_type))
                continue
            dtype = (b.data_type or "").upper()
            if (a.data_type or "") != (b.data_type or ""):
                out.append(TagChange(scope, b.name, "changed", "data_type", "type", a.data_type, b.data_type,
                                     b.data_type))
            if (a.alias_for or "") != (b.alias_for or ""):
                io = any(x and _IO_ADDR.match(x) for x in (a.alias_for, b.alias_for))
                out.append(TagChange(scope, b.name, "changed", "alias_for", "io" if io else "tag", a.alias_for,
                                     b.alias_for, b.data_type))
            if (a.description or "") != (b.description or ""):
                out.append(TagChange(scope, b.name, "changed", "description", "comment", a.description,
                                     b.description, b.data_type, noise=self.ignore_comments))
                if self.ignore_comments:
                    self._noise("comment_only")
            va = self.old_vals.get((scope, key[1]), {})
            vb = self.new_vals.get((scope, key[1]), {})
            for member in dict.fromkeys([*va, *vb]):
                x, y = va.get(member), vb.get(member)
                if x == y or (x is not None and y is not None and _same_number(x, y)):
                    continue
                last = member.rsplit(".", 1)[-1].upper()
                if dtype in TIMER_TYPES and last in RUNTIME_MEMBERS:
                    cat, noise = "runtime", True
                elif dtype in TIMER_TYPES and last == "PRE":
                    cat, noise = "preset", False
                elif dtype == "BOOL" or key[1] in written:
                    cat, noise = "runtime", True        # the logic writes it: an export snapshot, not a setting
                elif key[1] in self.alarm_tags:
                    cat, noise = "alarm", False
                else:
                    cat, noise = "setpoint", False
                if noise:
                    self._noise("runtime_values")
                out.append(TagChange(scope, b.name, "changed", member, cat, x, y, b.data_type, noise=noise))
        self.d.tags = out[:MAX_TAG_CHANGES]
        if len(out) > MAX_TAG_CHANGES:
            self.d.truncated = True

    # -- modules (I/O configuration) --
    def modules(self) -> None:
        def mods(ix: LogicIndex) -> dict[str, dict[str, Any]]:
            return {d.name.casefold(): {"name": d.name, **{f: getattr(d, f, None) for f in _MODULE_FIELDS}}
                    for d in ix.devices if not d.is_controller}

        a, b = mods(self.old), mods(self.new)
        for key in dict.fromkeys([*a, *b]):
            x, y = a.get(key), b.get(key)
            if x is None or y is None:
                m = x or y
                self.d.modules.append(ModuleChange(m["name"], "removed" if y is None else "added", before=x, after=y))
                continue
            diff = {f: [x[f], y[f]] for f in _MODULE_FIELDS if x[f] != y[f]}
            if diff:
                self.d.modules.append(ModuleChange(y["name"], "changed", diff, before=x, after=y))

    # -- structure --
    def structure(self) -> None:
        def sets(ix: LogicIndex) -> dict[str, dict[str, str]]:
            lm = ix.logic_map
            return {
                "program": {p.name.casefold(): p.name for p in lm.programs},
                "routine": {f"{r.program}/{r.name}".casefold(): f"{r.program}/{r.name}" for r in lm.routines},
                "aoi": {n.casefold(): n for n in lm.aois_defined},
                "task": {t.name.casefold(): t.name for t in lm.tasks},
            }

        a, b = sets(self.old), sets(self.new)
        for kind in ("program", "routine", "aoi", "task"):
            for k, name in a[kind].items():
                if k not in b[kind]:
                    self.d.structure.append(StructureChange(kind, name, "removed"))
            for k, name in b[kind].items():
                if k not in a[kind]:
                    self.d.structure.append(StructureChange(kind, name, "added"))

    def run(self) -> LogicDiff:
        self.structure()
        self.routines()
        self.tags()
        self.modules()
        self.alarms()
        if self.old.controller_name != self.new.controller_name:
            self.d.warnings.append(
                f"controller names differ ({self.old.controller_name} -> {self.new.controller_name}): "
                "these may be exports of different controllers")
        self.d.warnings.extend(self.new.warnings[:20])
        return self.d


def diff_logic(before: Any, after: Any, *, ignore_comments: bool = True, ignore_reorder: bool = True,
               max_rung_changes: int = MAX_RUNG_CHANGES) -> LogicDiff:
    """Diff two L5X exports (path, XML text or bytes). Raises L5XParseError for anything else."""
    old_ix, old_raw = _index(before)
    new_ix, new_raw = _index(after)
    return _Differ(old_ix, new_ix, _tag_values(old_raw), _tag_values(new_raw), ignore_comments=ignore_comments,
                   ignore_reorder=ignore_reorder, max_rungs=max_rung_changes).run()


def rung_citations(d: LogicDiff) -> list[str]:
    """Every citation a summary may use (rungs shown to the user, alarm bits)."""
    out: list[str] = [r.citation for r in d.rungs if not r.noise]
    for a in d.alarms:
        out.extend(a.citations)
    return list(dict.fromkeys(out))


__all__ = ["AlarmChange", "LogicDiff", "ModuleChange", "RungChange", "StructureChange", "TagChange",
           "diff_logic", "normalize_rung", "rung_citations"]
