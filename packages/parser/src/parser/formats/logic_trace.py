"""Fault-to-logic trace, parser side (brief 92): rung trees, cross-reference and rung conditions.

Built on top of ``rockwell_logic.analyze_logic`` (its public ``LogicMap`` output is unchanged and kept on
the index as ``logic_map``). This module adds what a controls engineer looks at when a fault appears:

* every rung (RLL) and structured-text line, with its comment, as a tree of instructions and branches;
* tag descriptions, alias chains and timer/counter presets;
* ``cross_reference(tag)``: every rung that sets, resets, writes or reads a tag (OTE/OTL/OTU, MOV/COP/CPS/
  CLR/... destinations, ST assignments), also through aliases and direct module addresses;
* ``conditions_for(rung, instr_id)``: the conditions on the paths that feed one output (XIC/XIO, compares,
  timer DN/TT bits, one-shots);
* ``resolve(operand)``: an operand through aliases to its module I/O address and the module's catalog number.

Deterministic text analysis, no LLM, no network. Read-only: it reads an exported file and never talks to a
controller. L5X files are untrusted: parsed with defusedxml only (via ``parse_l5x`` and ``ET.fromstring``).
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Optional, Union

from defusedxml import ElementTree as ET

from parser.core.device import Device
from parser.formats.rockwell_l5x import L5XParseError
from parser.formats.rockwell_logic import LogicMap, _load, analyze_logic

# ---- instruction tables (Logix 5000 Controllers General Instructions, Rockwell publication 1756-RM003) ----

CONTACTS = frozenset({"XIC", "XIO"})
ONE_SHOTS = frozenset({"ONS", "OSR", "OSF"})
COMPARES = frozenset({"EQU", "NEQ", "LES", "LEQ", "GRT", "GEQ", "LIM", "MEQ", "CMP"})
CONDITIONS = CONTACTS | ONE_SHOTS | COMPARES
COILS = {"OTE": "sets", "OTL": "sets", "OTU": "resets"}
TIMERS = frozenset({"TON", "TOF", "RTO", "TONR", "TOFR"})
COUNTERS = frozenset({"CTU", "CTD", "CTUD"})
# instruction -> index of its destination operand
DESTINATIONS = {
    "MOV": 1, "COP": 1, "CPS": 1, "FLL": 1, "MVM": 2, "BTD": 2, "ADD": 2, "SUB": 2, "MUL": 2, "DIV": 2,
    "MOD": 2, "SQR": 1, "NEG": 1, "ABS": 1, "AND": 2, "OR": 2, "XOR": 2, "NOT": 1, "CPT": 0, "TOD": 1,
    "FRD": 1, "CLR": 0, "RES": 0, "TON": 0, "TOF": 0, "RTO": 0, "CTU": 0, "CTD": 0, "SWPB": 2,
}
RESETS = frozenset({"CLR", "RES"})
TIMER_TYPES = frozenset({"TIMER", "COUNTER", "FBD_TIMER", "FBD_COUNTER"})
MEMBER_NOTES = {".dn": "done bit", ".tt": "timing bit", ".en": "enabled bit", ".cu": "count-up enable",
                ".cd": "count-down enable", ".ov": "overflow bit", ".un": "underflow bit",
                ".acc": "accumulated value", ".pre": "preset"}
_ST_KEYWORDS = frozenset({"and", "or", "xor", "not", "mod", "true", "false", "if", "then", "else", "elsif",
                          "end_if", "case", "of", "end_case", "for", "to", "by", "do", "end_for", "while",
                          "end_while", "repeat", "until", "end_repeat", "exit", "return"})
_BLOCK_OPEN = re.compile(r"\b(IF|CASE|FOR|WHILE|REPEAT)\b", re.IGNORECASE)
_BLOCK_CLOSE = re.compile(r"\b(END_IF|END_CASE|END_FOR|END_WHILE|END_REPEAT)\b", re.IGNORECASE)

# A reference: a colon address (Local:1:I.Data.5, S:FS) or a tag with members/indexes (Jam_Tmr.DN, A[3]).
_REF = re.compile(r"(?<![\w.:#])([A-Za-z_]\w*(?::\w+){1,2}(?:\.\w+|\[[^\[\]]*\])*|[A-Za-z_]\w*(?:\.\w+|\[[^\[\]]*\])*)")
_MODULE_ADDR = re.compile(r"^([A-Za-z_]\w*)(?::(\d+))?:([IOC])((?:\.\w+|\[\d+\])*)$")
_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)$|^(?:16#[0-9A-Fa-f_]+|2#[01_]+|8#[0-7_]+)$")
_ST_LINE_COMMENT = re.compile(r"\(\*(.*?)\*\)|//(.*)$")
_ST_STRING = re.compile(r"'(?:\$.|[^'$])*'")
_ST_ASSIGN = re.compile(r"^\s*(?P<target>[A-Za-z_][\w.\[\]:,]*)\s*:=\s*(?P<expr>.*?)\s*;?\s*$")


class RungSyntaxError(ValueError):
    pass


# ---- rung tree ------------------------------------------------------------------------------------

@dataclass
class Instr:
    id: int
    mnemonic: str
    operands: list[str]
    kind: str = "instr"


@dataclass
class Branch:
    legs: list[list["Node"]]
    kind: str = "branch"


Node = Union[Instr, Branch]


def _split_operands(body: str) -> list[str]:
    args, depth, bracket, start = [], 0, 0, 0
    for j, c in enumerate(body):
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "[":
            bracket += 1
        elif c == "]":
            bracket -= 1
        elif c == "," and depth == 0 and bracket == 0:
            args.append(body[start:j].strip())
            start = j + 1
    args.append(body[start:].strip())
    return [] if args == [""] else args


def parse_rung(text: str) -> tuple[list[Node], Optional[str]]:
    """RLL neutral text -> (tree, error). A rung that does not parse returns ([], reason), never raises."""
    counter = itertools.count()
    s = (text or "").strip()
    n = len(s)

    def series(i: int, stop: str) -> tuple[list[Node], int]:
        nodes: list[Node] = []
        while i < n:
            c = s[i]
            if c.isspace():
                i += 1
            elif c in stop:
                return nodes, i
            elif c == ";":
                return nodes, i
            elif c == "[":
                legs: list[list[Node]] = []
                i += 1
                while True:
                    leg, i = series(i, ",]")
                    legs.append(leg)
                    if i >= n:
                        raise RungSyntaxError("branch is not closed")
                    if s[i] == "]":
                        i += 1
                        break
                    i += 1                     # ','
                nodes.append(Branch(legs))
            else:
                m = re.compile(r"[A-Za-z_]\w*\(").match(s, i)
                if not m:
                    raise RungSyntaxError(f"unexpected {c!r} at {i}")
                j, depth = m.end(), 1
                while j < n and depth:
                    if s[j] == "(":
                        depth += 1
                    elif s[j] == ")":
                        depth -= 1
                    j += 1
                if depth:
                    raise RungSyntaxError("instruction is not closed")
                nodes.append(Instr(next(counter), m.group(0)[:-1].upper(), _split_operands(s[m.end():j - 1])))
                i = j
        if stop != "":
            raise RungSyntaxError("branch is not closed")
        return nodes, i

    try:
        tree, i = series(0, "")
        if i < n and s[i] != ";":
            raise RungSyntaxError(f"unexpected {s[i]!r} at {i}")
        return tree, None
    except RungSyntaxError as exc:
        return [], str(exc)


def walk(nodes: list[Node]) -> Iterator[Instr]:
    for nd in nodes:
        if isinstance(nd, Instr):
            yield nd
        else:
            for leg in nd.legs:
                yield from walk(leg)


def _contains(nd: Node, instr_id: int) -> bool:
    return any(i.id == instr_id for i in walk([nd]))


# ---- structured-text expressions ------------------------------------------------------------------

@dataclass
class StExpr:
    op: str                         # ref | lit | not | and | or | xor | = | <> | < | <= | > | >=
    args: list["StExpr"] = field(default_factory=list)
    ref: Optional[str] = None
    value: Optional[float] = None


_ST_TOKEN = re.compile(r"\s*(<>|<=|>=|:=|[()<>=&]|[A-Za-z_][\w.:\[\],]*|16#[0-9A-Fa-f_]+|\d+\.?\d*(?:[eE][+-]?\d+)?)")


def parse_st_expr(text: str) -> Optional[StExpr]:
    """Boolean/compare ST expression -> StExpr, or None when it uses anything else (arithmetic, calls)."""
    toks: list[str] = []
    pos, text = 0, text.strip()
    while pos < len(text):
        m = _ST_TOKEN.match(text, pos)
        if not m or not m.group(1):
            return None
        toks.append(m.group(1))
        pos = m.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
    k = 0

    def peek() -> Optional[str]:
        return toks[k] if k < len(toks) else None

    def take() -> str:
        nonlocal k
        k += 1
        return toks[k - 1]

    def binary(sub, names: tuple[str, ...], op: str):
        def f():
            left = sub()
            parts = [left]
            while (peek() or "").upper() in names:
                take()
                parts.append(sub())
            return parts[0] if len(parts) == 1 else StExpr(op, parts)
        return f

    def unary() -> StExpr:
        if (peek() or "").upper() == "NOT":
            take()
            return StExpr("not", [unary()])
        return compare()

    def compare() -> StExpr:
        left = atom()
        if peek() in ("=", "<>", "<", "<=", ">", ">="):
            op = take()
            return StExpr(op, [left, atom()])
        return left

    def atom() -> StExpr:
        t = peek()
        if t is None:
            raise RungSyntaxError("expression ends early")
        take()
        if t == "(":
            e = or_()
            if peek() != ")":
                raise RungSyntaxError("missing )")
            take()
            return e
        if t.upper() in ("TRUE", "FALSE"):
            return StExpr("lit", value=1.0 if t.upper() == "TRUE" else 0.0)
        if _NUMBER.match(t):
            return StExpr("lit", value=_number(t))
        if re.match(r"[A-Za-z_]", t) and t.casefold() not in _ST_KEYWORDS:
            return StExpr("ref", ref=t)
        raise RungSyntaxError(f"unexpected {t!r}")

    and_ = binary(unary, ("AND", "&"), "and")
    xor_ = binary(and_, ("XOR",), "xor")
    or_ = binary(xor_, ("OR",), "or")
    try:
        e = or_()
        return e if k == len(toks) else None
    except RungSyntaxError:
        return None


def _number(t: str) -> Optional[float]:
    t = t.replace("_", "")
    try:
        if "#" in t:
            base, digits = t.split("#", 1)
            return float(int(digits, int(base)))
        return float(t)
    except ValueError:
        return None


def refs_in(text: str) -> list[str]:
    """Tag references in an operand or ST expression (no literals, '?', keywords or instruction names)."""
    out = []
    for m in _REF.finditer(text or ""):
        tok = m.group(1)
        end = m.end()
        if end < len(text) and text[end] == "(":            # a function / instruction call, not a tag
            continue
        if tok.casefold() in _ST_KEYWORDS:
            continue
        out.append(tok)
    return out


# ---- index data -----------------------------------------------------------------------------------

@dataclass
class TagInfo:
    scope: str                       # "controller" or the program name
    name: str
    data_type: Optional[str]
    tag_type: str                    # Base, Alias, Produced, Consumed
    alias_for: Optional[str]
    description: Optional[str]
    dimensions: Optional[str] = None
    preset: Optional[int] = None     # TIMER / COUNTER PRE from the exported tag data


@dataclass
class OperandInfo:
    text: str
    tag: Optional[str] = None        # declared base tag name
    member: str = ""                 # ".DN", "[12]", ...
    scope: Optional[str] = None
    data_type: Optional[str] = None
    description: Optional[str] = None
    alias_chain: list[str] = field(default_factory=list)
    address: Optional[str] = None    # module I/O address it resolves to, e.g. Local:1:I.Data.5
    module: Optional[str] = None
    catalog_number: Optional[str] = None
    vendor: Optional[str] = None
    slot: Optional[int] = None
    module_description: Optional[str] = None
    preset: Optional[int] = None
    member_note: Optional[str] = None
    literal: Optional[float] = None
    system: bool = False             # controller status (S:FS, S:N ...)


@dataclass
class RungInfo:
    program: str
    routine: str
    kind: str                        # "rung" (RLL) or "line" (ST)
    number: int
    text: str
    comment: Optional[str]
    tree: list[Node] = field(default_factory=list)
    parse_error: Optional[str] = None
    st_target: Optional[str] = None
    st_expr_text: Optional[str] = None
    st_expr: Optional[StExpr] = None
    st_in_block: bool = False        # inside IF/CASE/FOR...: conditions are on other lines

    @property
    def citation(self) -> str:
        return f"{self.program}/{self.routine} {self.kind} {self.number}"

    def instructions(self) -> list[Instr]:
        return list(walk(self.tree))


@dataclass
class TagAccess:
    rung: RungInfo
    role: str                        # sets | resets | writes | reads
    instruction: Optional[str]       # RLL mnemonic; None for ST
    operand: str                     # as written in the logic
    match: str                       # exact | member | whole | address
    instr_id: Optional[int] = None   # the instruction in rung.tree (RLL)


@dataclass
class Condition:
    instr_id: int
    mnemonic: str
    operands: list[str]
    kind: str                        # contact | timer_bit | one_shot | compare
    negated: bool = False


# ---- index -------------------------------------------------------------------------------------

def _canon(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def _split_ref(ref: str) -> tuple[str, str]:
    """'Jam_Tmr.DN' -> ('Jam_Tmr', '.DN'); 'Local:1:I.Data.5' -> ('Local:1:I.Data.5', '')."""
    if ":" in ref:
        return ref, ""
    m = re.match(r"[A-Za-z_]\w*", ref)
    return (m.group(0), ref[m.end():]) if m else (ref, "")


def _relation(operand: str, target: str) -> Optional[str]:
    if operand == target:
        return "exact"
    if operand.startswith(target) and operand[len(target):len(target) + 1] in (".", "["):
        return "member"
    if target.startswith(operand) and target[len(operand):len(operand) + 1] in (".", "["):
        return "whole"
    return None


@dataclass
class LogicIndex:
    controller_name: str
    logic_map: LogicMap
    devices: list[Device]
    module_descriptions: dict[str, str]
    controller_tags: dict[str, TagInfo]
    program_tags: dict[str, dict[str, TagInfo]]
    rungs: list[RungInfo]
    warnings: list[str] = field(default_factory=list)

    @property
    def has_logic(self) -> bool:
        return bool(self.rungs)

    @property
    def programs(self) -> list[str]:
        return list(self.program_tags)

    # -- tags --
    def tag(self, name: str, program: Optional[str] = None) -> Optional[TagInfo]:
        key = name.casefold()
        if program and key in self.program_tags.get(program, {}):
            return self.program_tags[program][key]
        if key in self.controller_tags:
            return self.controller_tags[key]
        if program is None:
            for tags in self.program_tags.values():
                if key in tags:
                    return tags[key]
        return None

    def all_tags(self) -> list[TagInfo]:
        return [*self.controller_tags.values(), *(t for p in self.program_tags.values() for t in p.values())]

    def rung(self, program: str, routine: str, number: int, kind: str = "rung") -> Optional[RungInfo]:
        for r in self.rungs:
            if (r.program.casefold(), r.routine.casefold(), r.number, r.kind) == (
                    program.casefold(), routine.casefold(), number, kind):
                return r
        return None

    # -- resolution --
    def _module(self, name: str, slot: Optional[str]) -> Optional[Device]:
        key = name.casefold()
        if slot is not None:
            for d in self.devices:
                if (d.parent or "").casefold() == key and d.slot == int(slot):
                    return d
            return None
        for d in self.devices:
            if not d.is_controller and d.name.casefold() == key:
                return d
        return None

    def _address_of(self, ref: str, program: Optional[str]) -> tuple[Optional[str], list[str]]:
        """Follow an alias chain: ('Local:1:I.Data.5', ['Cap_Present', 'Cap_Eye']) or (None, chain)."""
        chain: list[str] = []
        cur = ref.strip()
        for _ in range(16):
            if _MODULE_ADDR.match(cur):
                return cur, chain
            base, member = _split_ref(cur)
            t = self.tag(base, program)
            if t is None or t.tag_type != "Alias" or not t.alias_for:
                return None, chain
            if t.name in chain:
                return None, chain                       # alias cycle
            chain.append(t.name)
            cur = t.alias_for.strip() + member
        return None, chain

    def canonical(self, ref: str, program: Optional[str]) -> str:
        addr, _ = self._address_of(ref, program)
        return _canon(addr or ref)

    def resolve(self, text: str, program: Optional[str] = None) -> OperandInfo:
        text = (text or "").strip()
        op = OperandInfo(text=text)
        if _NUMBER.match(text):
            op.literal = _number(text)
            return op
        if text in ("", "?"):
            return op
        addr, chain = self._address_of(text, program)
        m = _MODULE_ADDR.match(text)
        if ":" in text and not m:
            op.system = True                              # S:FS, S:N ... controller status
            return op
        if not m:
            base, member = _split_ref(text)
            t = self.tag(base, program)
            if t is not None:
                op.tag, op.member, op.scope = t.name, member, t.scope
                op.data_type, op.description, op.preset = t.data_type, t.description, t.preset
                op.member_note = MEMBER_NOTES.get(member.casefold())
            op.alias_chain = chain
            if chain and op.data_type is None:
                # the alias target's type, if the chain ends on a base tag
                last = self.tag(_split_ref(self.tag(chain[-1], program).alias_for or "")[0], program)
                if last is not None:
                    op.data_type = last.data_type
        if addr:
            op.address = addr
            am = _MODULE_ADDR.match(addr)
            dev = self._module(am.group(1), am.group(2)) if am else None
            if dev is not None:
                op.module, op.catalog_number, op.vendor, op.slot = dev.name, dev.catalog_number, dev.vendor, dev.slot
                op.module_description = self.module_descriptions.get(dev.name)
        return op

    # -- cross-reference --
    def cross_reference(self, tag: str, program: Optional[str] = None) -> list[TagAccess]:
        """Every rung/line that sets, resets, writes or reads ``tag`` (with member/index), in program order."""
        target_raw = _canon(tag)
        out: list[TagAccess] = []
        for r in self.rungs:
            if program and r.program.casefold() != program.casefold():
                continue
            target_addr = self.canonical(tag, r.program)
            for role, instr, operand, instr_id in _accesses(r, self):
                rel = None
                for ref in refs_in(operand) if role == "reads" else [operand]:
                    raw = _canon(ref)
                    rel = _relation(raw, target_raw)
                    if rel is None:
                        resolved = self.canonical(ref, r.program)
                        if (resolved != raw or target_addr != target_raw) and _relation(resolved, target_addr):
                            rel = "address"
                    if rel:
                        operand = ref if role == "reads" else operand
                        break
                if rel is None:
                    continue
                if role != "reads" and rel == "member":
                    role = "writes"                       # writes part of the tag (a member or element)
                out.append(TagAccess(r, role, instr, operand, rel, instr_id))
        return _dedupe(out)


def _dedupe(xs: list[TagAccess]) -> list[TagAccess]:
    seen, out = set(), []
    for a in xs:
        key = (a.rung.citation, a.role, a.instr_id, _canon(a.operand))
        if key not in seen:
            seen.add(key)
            out.append(a)
    return out


def _accesses(r: RungInfo, ix: LogicIndex) -> Iterator[tuple[str, Optional[str], str, Optional[int]]]:
    """(role, instruction, operand, instr_id) for every operand in a rung/line."""
    if r.kind == "rung":
        for ins in r.instructions():
            dest = None
            if ins.mnemonic in COILS and ins.operands:
                dest = 0
                yield COILS[ins.mnemonic], ins.mnemonic, ins.operands[0], ins.id
            elif ins.mnemonic in DESTINATIONS and len(ins.operands) > DESTINATIONS[ins.mnemonic]:
                dest = DESTINATIONS[ins.mnemonic]
                role = "resets" if ins.mnemonic in RESETS else "writes"
                yield role, ins.mnemonic, ins.operands[dest], ins.id
            for k, opnd in enumerate(ins.operands):
                if k != dest:
                    yield "reads", ins.mnemonic, opnd, ins.id
        return
    # structured text
    if r.st_target:
        t = ix.tag(_split_ref(r.st_target)[0], r.program)
        expr = (r.st_expr_text or "").strip().upper()
        if expr in ("0", "FALSE"):
            role = "resets"
        elif t is not None and (t.data_type or "").upper() == "BOOL" or expr in ("1", "TRUE"):
            role = "sets"
        else:
            role = "writes"
        yield role, None, r.st_target, None
        yield "reads", None, r.st_expr_text or "", None
    else:
        yield "reads", None, r.text, None


def conditions_for(rung: RungInfo, instr_id: int) -> list[Condition]:
    """Condition instructions on the paths that feed instruction ``instr_id`` (RLL only)."""
    def cond(ins: Instr) -> Condition:
        kind = "contact"
        if ins.mnemonic in ONE_SHOTS:
            kind = "one_shot"
        elif ins.mnemonic in COMPARES:
            kind = "compare"
        elif ins.operands and re.search(r"\.(DN|TT|EN|CU|CD|OV|UN)$", ins.operands[0], re.IGNORECASE):
            kind = "timer_bit"
        return Condition(ins.id, ins.mnemonic, list(ins.operands), kind, ins.mnemonic == "XIO")

    def all_conds(nodes: list[Node]) -> list[Condition]:
        return [cond(i) for i in walk(nodes) if i.mnemonic in CONDITIONS]

    def before(nodes: list[Node]) -> list[Condition]:
        out: list[Condition] = []
        for nd in nodes:
            if isinstance(nd, Instr):
                if nd.id == instr_id:
                    return out
                if nd.mnemonic in CONDITIONS:
                    out.append(cond(nd))
            elif _contains(nd, instr_id):
                leg = next(lg for lg in nd.legs if any(_contains(x, instr_id) for x in lg))
                return out + before(leg)
            else:
                out += all_conds([nd])
        return out

    return before(rung.tree)


# ---- building the index ------------------------------------------------------------------------

def _text(el, tag: str) -> Optional[str]:
    child = el.find(tag)
    if child is None:
        return None
    t = "".join(child.itertext()).strip()
    return t or None


def _read_tags(container, scope: str) -> dict[str, TagInfo]:
    out: dict[str, TagInfo] = {}
    tags = container.find("Tags") if container is not None else None
    if tags is None:
        return out
    for t in tags.findall("Tag"):
        name = t.get("Name", "")
        preset = None
        for m in t.findall(".//DataValueMember"):
            if m.get("Name", "").upper() == "PRE":
                try:
                    preset = int(float(m.get("Value", "")))
                except ValueError:
                    preset = None
                break
        out[name.casefold()] = TagInfo(scope, name, t.get("DataType"), t.get("TagType", "Base"), t.get("AliasFor"),
                                       _text(t, "Description"), t.get("Dimensions"), preset)
    return out


def _st_lines(routine, program: str, rname: str) -> list[RungInfo]:
    out: list[RungInfo] = []
    depth = 0
    for line in routine.findall("./STContent/Line"):
        raw = "".join(line.itertext())
        comments = [(a or b or "").strip() for a, b in _ST_LINE_COMMENT.findall(raw)]
        code = _ST_STRING.sub("''", _ST_LINE_COMMENT.sub(" ", raw)).strip()
        try:
            number = int(line.get("Number", "0"))
        except ValueError:
            number = 0
        info = RungInfo(program, rname, "line", number, raw.strip(), "; ".join(c for c in comments if c) or None)
        m = _ST_ASSIGN.match(code) if ":=" in code else None
        if m and not _BLOCK_OPEN.search(code.split(":=")[0]):
            info.st_target = m.group("target")
            info.st_expr_text = m.group("expr")
            info.st_expr = parse_st_expr(m.group("expr"))
            info.st_in_block = depth > 0
        elif ":=" in code:
            # assignment on a line that also opens a block (IF x THEN y := 1;): conditions are on this line
            inner = re.search(r"\b(?:THEN|ELSE|DO)\b\s*([A-Za-z_][\w.\[\]]*)\s*:=\s*(.*?);", code, re.IGNORECASE)
            if inner:
                info.st_target, info.st_expr_text = inner.group(1), inner.group(2)
                info.st_in_block = True
        depth += len(_BLOCK_OPEN.findall(code)) - len(_BLOCK_CLOSE.findall(code))
        depth = max(depth, 0)
        if code or info.comment:
            out.append(info)
    return out


def build_logic_index(source: str | Path | bytes) -> LogicIndex:
    """Index an L5X export (path, XML string or bytes). Raises L5XParseError for anything else."""
    raw = _load(source)
    lm = analyze_logic(raw)              # validates the export; defusedxml blocks entity attacks
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:  # type: ignore[attr-defined]
        raise L5XParseError(f"Not valid XML: {exc}") from exc
    ctrl = root.find("Controller")
    mod_desc = {}
    for m in ctrl.findall("./Modules/Module"):
        d = _text(m, "Description")
        if d:
            mod_desc[m.get("Name", "")] = d
    ix = LogicIndex(controller_name=lm.controller_name, logic_map=lm, devices=list(lm.devices),
                    module_descriptions=mod_desc, controller_tags=_read_tags(ctrl, "controller"),
                    program_tags={}, rungs=[], warnings=list(lm.warnings))
    for p in ctrl.findall("./Programs/Program"):
        pname = p.get("Name", "")
        ix.program_tags[pname] = _read_tags(p, pname)
        for r in p.findall("./Routines/Routine"):
            rname = r.get("Name", "")
            for rung in r.findall("./RLLContent/Rung"):
                text = _text(rung, "Text") or ""
                tree, err = parse_rung(text)
                try:
                    number = int(rung.get("Number", "0"))
                except ValueError:
                    number = 0
                ix.rungs.append(RungInfo(pname, rname, "rung", number, text, _text(rung, "Comment"), tree, err))
                if err:
                    ix.warnings.append(f"{pname}/{rname} rung {number}: not read ({err})")
            ix.rungs.extend(_st_lines(r, pname, rname))
    return ix


__all__ = [
    "Branch", "COMPARES", "CONDITIONS", "CONTACTS", "Condition", "Instr", "LogicIndex", "Node", "ONE_SHOTS",
    "OperandInfo", "RungInfo", "StExpr", "TIMERS", "TagAccess", "TagInfo", "build_logic_index", "conditions_for",
    "parse_rung", "parse_st_expr", "refs_in", "walk",
]
