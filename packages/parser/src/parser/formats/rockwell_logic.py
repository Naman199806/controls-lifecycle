"""Program-logic dependency map for L5X exports: "what depends on this module?".

Deterministic text analysis of RLL rungs and ST lines. No LLM, no network. The
LLM layers explain the result; this module is the ground truth.

Module I/O references recognised (Rockwell tag addressing):
    Local:<slot>:I|O|C.<member>      card in the local chassis, by slot
    <Module>:<slot>:I|O|C...         card behind a remote adapter, by slot
    <Module>:I|O|C...                module by name
References made through alias tags (including alias-of-alias) are resolved.
L5X files are untrusted: parsed with defusedxml only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from defusedxml import ElementTree as ET

from parser.core.device import Device
from parser.formats.rockwell_l5x import L5XParseError, parse_l5x

_MODULE_REF = re.compile(r"(?<![\w:.])([A-Za-z_]\w*)(?::(\d+))?:([IOC])(?!\w)((?:\.\w+|\[\d+\])*)")
_IDENT = re.compile(r"(?<![\w.:])([A-Za-z_]\w*)(?![\w:])")
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_ST_COMMENT = re.compile(r"\(\*.*?\*\)|//.*$")
_ST_STRING = re.compile(r"'(?:\$.|[^'$])*'")


@dataclass
class Program:
    name: str


@dataclass
class Routine:
    program: str
    name: str
    type: str


@dataclass
class Task:
    name: str
    type: Optional[str]
    programs: list[str] = field(default_factory=list)


@dataclass
class LogicTag:
    scope: str                    # "controller" or the program name
    name: str
    data_type: Optional[str]
    tag_type: str                 # Base, Alias, Produced, Consumed
    alias_for: Optional[str] = None


@dataclass
class Reference:
    module: str                   # configured module name the reference resolves to
    program: str
    routine: str
    kind: str                     # "rung" or "line"
    number: int
    text: str                     # operand as written in the logic
    resolved: str                 # module address it resolves to, e.g. "Filler_VFD:I.Ready"
    direction: str                # I, O or C
    via_alias: Optional[str] = None
    instruction: Optional[str] = None   # RLL mnemonic; None for ST


@dataclass
class MsgInstruction:
    program: str
    routine: str
    number: int
    tag: str
    path: Optional[str]
    message_type: Optional[str]
    target_module: Optional[str]  # module whose IP appears in the path, if any


@dataclass
class ObjectAccess:
    instruction: str              # GSV or SSV
    program: str
    routine: str
    number: int
    module: str
    attribute: Optional[str]


@dataclass
class ProducedConsumed:
    name: str
    kind: str                     # "produced" or "consumed"
    producer: Optional[str] = None
    remote_tag: Optional[str] = None


@dataclass
class LogicMap:
    controller_name: str
    devices: list[Device] = field(default_factory=list)
    programs: list[Program] = field(default_factory=list)
    routines: list[Routine] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)
    tags: list[LogicTag] = field(default_factory=list)
    aois_defined: list[str] = field(default_factory=list)
    aois_used: list[str] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)
    messages: list[MsgInstruction] = field(default_factory=list)
    object_accesses: list[ObjectAccess] = field(default_factory=list)
    produced_consumed: list[ProducedConsumed] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def dependents_of(self, module_name: str) -> list[Reference]:
        """Every logic location that reads, writes or queries this module."""
        key = module_name.casefold()
        return [r for r in self.references if r.module.casefold() == key]

    def modules_without_references(self) -> list[str]:
        """Configured modules nothing in the program touches (the controller is excluded).

        A bridge/adapter counts as used when any module behind it is used.
        """
        used = {r.module.casefold() for r in self.references}
        used |= {a.module.casefold() for a in self.object_accesses}
        parents = {d.name.casefold(): (d.parent or "").casefold() for d in self.devices}
        # Propagate "used" up through parent modules
        for name in list(used):
            seen = set()
            while name in parents and parents[name] and parents[name] not in seen:
                seen.add(name)
                name = parents[name]
                used.add(name)
        return [d.name for d in self.devices
                if not d.is_controller and d.name.casefold() not in used]


def _load(source: str | Path | bytes) -> bytes:
    if isinstance(source, bytes):
        return source
    if isinstance(source, Path) or not source.lstrip().startswith("<"):
        return Path(source).read_bytes()
    return source.encode("utf-8")


def _parse_instructions(text: str) -> list[tuple[str, list[str]]]:
    """Split RLL text like 'XIC(a)[OTE(b),OTE(c)];' into (mnemonic, [operands])."""
    out: list[tuple[str, list[str]]] = []
    i, n = 0, len(text)
    while i < n:
        m = re.compile(r"[A-Za-z_]\w*\(").match(text, i)
        if not m:
            i += 1
            continue
        j, depth, start, args = m.end(), 1, m.end(), []
        bracket = 0
        while j < n and depth:
            c = text[j]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            elif c == "[":
                bracket += 1
            elif c == "]":
                bracket -= 1
            elif c == "," and depth == 1 and bracket == 0:
                args.append(text[start:j].strip())
                start = j + 1
            j += 1
        args.append(text[start:j - 1].strip())
        out.append((m.group(0)[:-1], args))
        i = j
    return out


class _Analyzer:
    def __init__(self, root, devices: list[Device], lm: LogicMap):
        self.root, self.devices, self.lm = root, devices, lm
        self.ctrl_tags: dict[str, LogicTag] = {}
        self.prog_tags: dict[str, dict[str, LogicTag]] = {}
        self.msg_params: dict[tuple[str, str], tuple[Optional[str], Optional[str]]] = {}
        self.aoi_names: set[str] = set()
        self.aoi_used: set[str] = set()

    # ---- module lookup -------------------------------------------------
    def find_module(self, name: str, slot: Optional[str]) -> Optional[str]:
        key = name.casefold()
        if slot is not None:
            for d in self.devices:
                if (d.parent or "").casefold() == key and d.slot == int(slot):
                    return d.name
            return None
        for d in self.devices:
            if not d.is_controller and d.name.casefold() == key:
                return d.name
        return None

    # ---- tags ----------------------------------------------------------
    def read_tags(self, container, scope: str, store: dict[str, LogicTag]) -> None:
        tags = container.find("Tags") if container is not None else None
        if tags is None:
            return
        for t in tags.findall("Tag"):
            name, ttype = t.get("Name", ""), t.get("TagType", "Base")
            tag = LogicTag(scope, name, t.get("DataType"), ttype, t.get("AliasFor"))
            store[name.casefold()] = tag
            self.lm.tags.append(tag)
            if ttype == "Produced":
                self.lm.produced_consumed.append(ProducedConsumed(name, "produced"))
            elif ttype == "Consumed":
                info = t.find("ConsumeInfo")
                self.lm.produced_consumed.append(ProducedConsumed(
                    name, "consumed",
                    info.get("Producer") if info is not None else None,
                    info.get("RemoteTag") if info is not None else None))
            mp = t.find(".//MessageParameters")
            if mp is not None:
                self.msg_params[(scope, name.casefold())] = (mp.get("ConnectionPath"), mp.get("MessageType"))

    def lookup_tag(self, name: str, program: str) -> Optional[LogicTag]:
        key = name.casefold()
        return self.prog_tags.get(program, {}).get(key) or self.ctrl_tags.get(key)

    def resolve_alias(self, name: str, program: str) -> Optional[tuple[str, str]]:
        """Follow an alias chain to a module address. Returns (alias_name, resolved) or None."""
        cur_name, seen = name, set()
        while True:
            tag = self.lookup_tag(cur_name, program)
            if tag is None or tag.tag_type != "Alias" or not tag.alias_for:
                return None
            if tag.name.casefold() in seen:
                return None  # cycle
            seen.add(tag.name.casefold())
            target = tag.alias_for.strip()
            if _MODULE_REF.match(target):
                return name, target
            base = re.match(r"[A-Za-z_]\w*", target)
            if not base:
                return None
            cur_name = base.group(0)

    # ---- logic scanning ------------------------------------------------
    def scan_text(self, text: str, program: str, routine: str, kind: str, number: int,
                  instruction: Optional[str]) -> None:
        masked = text
        for m in _MODULE_REF.finditer(text):
            mod = self.find_module(m.group(1), m.group(2))
            if mod:
                self.lm.references.append(Reference(
                    mod, program, routine, kind, number, m.group(0), m.group(0), m.group(3),
                    None, instruction))
            masked = masked[:m.start()] + " " * (m.end() - m.start()) + masked[m.end():]
        for m in _IDENT.finditer(masked):
            res = self.resolve_alias(m.group(1), program)
            if not res:
                continue
            ref = _MODULE_REF.match(res[1])
            mod = self.find_module(ref.group(1), ref.group(2)) if ref else None
            if mod:
                end = m.end()
                tail = re.compile(r"(?:\.\w+|\[\d+\])*").match(masked, end)
                self.lm.references.append(Reference(
                    mod, program, routine, kind, number, masked[m.start():tail.end()], res[1],
                    ref.group(3), res[0], instruction))

    def scan_rung(self, text: str, program: str, routine: str, number: int) -> None:
        for mnemonic, args in _parse_instructions(text):
            up = mnemonic.upper()
            if mnemonic in self.aoi_names or mnemonic.casefold() in {a.casefold() for a in self.aoi_names}:
                self.aoi_used.add(next(a for a in self.aoi_names if a.casefold() == mnemonic.casefold()))
            if up == "MSG" and args:
                self.record_msg(args[0], program, routine, number)
            if up in ("GSV", "SSV") and len(args) >= 2 and args[0].casefold() == "module":
                mod = self.find_module(args[1], None)
                if mod:
                    self.lm.object_accesses.append(ObjectAccess(
                        up, program, routine, number, mod, args[2] if len(args) > 2 else None))
                    self.lm.references.append(Reference(
                        mod, program, routine, "rung", number, f"{up}(Module,{args[1]})",
                        args[1], "C", None, up))
            for arg in args:
                if up in ("GSV", "SSV") and arg is args[0]:
                    continue
                self.scan_text(arg, program, routine, "rung", number, up)

    def record_msg(self, tag: str, program: str, routine: str, number: int) -> None:
        base = re.match(r"[A-Za-z_]\w*", tag)
        path = mtype = None
        if base:
            key = base.group(0).casefold()
            path, mtype = (self.msg_params.get((program, key))
                           or self.msg_params.get(("controller", key)) or (None, None))
        target = None
        if path:
            for ip in _IP.findall(path):
                for d in self.devices:
                    if d.address == ip:
                        target = d.name
        self.lm.messages.append(MsgInstruction(program, routine, number, tag, path, mtype, target))

    def run(self) -> None:
        ctrl = self.root.find("Controller")
        for a in ctrl.findall("./AddOnInstructionDefinitions/AddOnInstructionDefinition"):
            self.aoi_names.add(a.get("Name", ""))
        self.read_tags(ctrl, "controller", self.ctrl_tags)
        programs = ctrl.findall("./Programs/Program")
        for p in programs:
            pname = p.get("Name", "")
            self.lm.programs.append(Program(pname))
            self.prog_tags[pname] = {}
            self.read_tags(p, pname, self.prog_tags[pname])
        for p in programs:
            pname = p.get("Name", "")
            for r in p.findall("./Routines/Routine"):
                rname, rtype = r.get("Name", ""), r.get("Type", "RLL")
                self.lm.routines.append(Routine(pname, rname, rtype))
                for rung in r.findall("./RLLContent/Rung"):
                    text = rung.findtext("Text") or ""
                    self.scan_rung(text, pname, rname, int(rung.get("Number", "0")))
                for line in r.findall("./STContent/Line"):
                    text = _ST_STRING.sub("''", _ST_COMMENT.sub("", line.text or ""))
                    self.scan_text(text, pname, rname, "line", int(line.get("Number", "0")), None)
        for t in ctrl.findall("./Tasks/Task"):
            self.lm.tasks.append(Task(
                t.get("Name", ""), t.get("Type"),
                [s.get("Name", "") for s in t.findall("./ScheduledPrograms/ScheduledProgram")]))
        self.lm.aois_defined = sorted(self.aoi_names)
        self.lm.aois_used = sorted(self.aoi_used)


def analyze_logic(source: str | Path | bytes) -> LogicMap:
    """Build a LogicMap from an L5X path, XML string or bytes.

    Raises L5XParseError for anything that is not a whole-controller L5X export.
    """
    raw = _load(source)
    base = parse_l5x(raw)  # validates structure; defusedxml blocks entity attacks
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:  # type: ignore[attr-defined]
        raise L5XParseError(f"Not valid XML: {exc}") from exc
    lm = LogicMap(controller_name=base.controller_name, devices=list(base.devices),
                  warnings=list(base.warnings))
    _Analyzer(root, lm.devices, lm).run()
    return lm
