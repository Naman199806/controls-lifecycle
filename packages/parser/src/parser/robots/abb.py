"""Read ABB RAPID modules (.mod, .modx, .sys) and an ABB system summary (XML, via defusedxml).

RAPID is case-insensitive text: `MODULE name ... ENDMODULE` holding data declarations and
`PROC`/`FUNC`/`TRAP` routines (ABB "Technical reference manual - RAPID overview"). I/O signals
are read from the I/O instructions and functions that name them (SetDO, WaitDI, DInput, ...).
Read-only: nothing here talks to a controller.
"""
from __future__ import annotations

import re
from typing import Optional

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from .common import RobotParseError, decode_text, direction_of
from .fanuc import controller_devices
from .model import IOSignal, RobotProgram, RobotProgramSummary, RobotResult

VENDOR = "ABB"
KIND = "abb_rapid"

_MODULE = re.compile(r"^\s*MODULE\s+([A-Za-z_]\w*)", re.IGNORECASE | re.MULTILINE)
_ROUTINE = re.compile(r"^\s*(?:LOCAL\s+)?(PROC|FUNC|TRAP)\s+(?:(\w+)\s+)?(\w+)\s*(?:\(|$)", re.IGNORECASE)
_ROUTINE_END = re.compile(r"^\s*(ENDPROC|ENDFUNC|ENDTRAP)\b", re.IGNORECASE)
_DATA = re.compile(r"^\s*(?:LOCAL\s+|TASK\s+)*(?:PERS|VAR|CONST)\s+(tooldata|wobjdata)\s+(\w+)", re.IGNORECASE)
_STATEMENT = re.compile(r"^\s*([A-Za-z_]\w*)(\s*)(.*)$", re.DOTALL)
# Block keywords end a statement even without a `;` (IF x THEN SetDO ...; ENDIF next line).
_BLOCK_SPLIT = re.compile(r"\b(?:THEN|ELSE|DO|ENDIF|ENDWHILE|ENDFOR|ENDTEST)\b|\b(?:CASE\b[^:\n]*|DEFAULT)\s*:(?!=)",
                          re.IGNORECASE)
_STRING = re.compile(r'"[^"]*"')
_OPTIONAL_ARG = re.compile(r"\\\w+(?:\s*:=\s*[^,;\\]*)?")

# Instruction -> signal kind of its first positional argument.
_IO_INSTR = {
    "setdo": "DO", "set": "DO", "reset": "DO", "pulsedo": "DO", "invertdo": "DO", "waitdo": "DO",
    "waitdi": "DI", "setgo": "GO", "waitgo": "GO", "waitgi": "GI", "setao": "AO", "waitai": "AI",
    "waitao": "AO",
}
# Functions that read a signal: DInput(diX) etc.
_IO_FUNC = re.compile(r"\b(DInput|DOutput|GInput|GOutput|AInput|AOutput|TestDI)\s*\(\s*(\w+)", re.IGNORECASE)
_IO_FUNC_KIND = {"dinput": "DI", "testdi": "DI", "doutput": "DO", "ginput": "GI", "goutput": "GO",
                 "ainput": "AI", "aoutput": "AO"}
_MOTION = {"movej", "movel", "movec", "moveabsj", "moveextj", "movejdo", "moveldo", "movecdo",
           "movejsync", "movelsync", "movecsync", "triggl", "triggj", "triggc", "searchl", "searchc"}
# Built-in instructions and keywords: a statement starting with one of these is not a routine call.
_BUILTIN = _MOTION | set(_IO_INSTR) | {
    "if", "elseif", "else", "endif", "while", "endwhile", "for", "endfor", "test", "case", "default",
    "endtest", "goto", "return", "raise", "retry", "trynext", "error", "backward", "undo", "exit",
    "exitcycle", "stop", "break", "waittime", "waituntil", "waitrob", "waitload", "tpwrite", "tperase",
    "tpreadfk", "tpreadnum", "confl", "confj", "accset", "velset", "singarea", "idelete", "connect",
    "isignaldi", "isignaldo", "isignalgi", "isignalgo", "itimer", "iwatch", "isleep", "ienable",
    "idisable", "incr", "decr", "add", "clear", "stopmove", "startmove", "clearpath", "storepath",
    "restopath", "load", "unload", "startload", "open", "close", "write", "writestrbin", "errwrite",
    "errlog", "triggio", "triggequip", "gripload", "motionsup", "pathacclim", "callbyvar", "skipwarn",
    "local", "pers", "var", "const", "task", "module", "endmodule", "proc", "endproc", "func",
    "endfunc", "trap", "endtrap", "then", "do", "not", "and", "or",
}


def _statements(text: str) -> list[str]:
    """Split RAPID code into `;`-terminated statements, comments and strings removed."""
    lines = []
    for line in text.splitlines():
        line = _STRING.sub('""', line)
        lines.append(line.split("!", 1)[0])
    out: list[str] = []
    for chunk in "\n".join(lines).split(";"):
        out.extend(piece.strip() for piece in _BLOCK_SPLIT.split(chunk) if piece.strip())
    return out


def _first_positional(args: str) -> Optional[str]:
    rest = _OPTIONAL_ARG.sub("", args)
    for part in rest.split(","):
        word = part.strip()
        if re.fullmatch(r"[A-Za-z_]\w*", word):
            return word
        if word:
            return None
    return None


def parse_abb_rapid(data: bytes | str, filename: str = "") -> RobotResult:
    """Parse one RAPID module into a RobotProgramSummary (routines, I/O, tools, work objects)."""
    text = decode_text(data, "ABB RAPID module")
    m = _MODULE.search(text)
    if not m:
        raise RobotParseError("Not an ABB RAPID module: no MODULE header")
    warnings: list[str] = []
    if not re.search(r"^\s*ENDMODULE\b", text, re.IGNORECASE | re.MULTILINE):
        warnings.append("No ENDMODULE line: the module may be truncated")
    summary = RobotProgramSummary(vendor=VENDOR, module=m.group(1))

    # Cut the module into routine bodies (line based: RAPID puts PROC/ENDPROC on their own lines).
    routines: list[tuple[RobotProgram, list[str]]] = []
    current: Optional[tuple[RobotProgram, list[str]]] = None
    tools: list[str] = []
    wobjs: list[str] = []
    for line in text.splitlines():
        code = line.split("!", 1)[0]
        dm = _DATA.match(code)
        if dm and current is None:
            target = tools if dm.group(1).lower() == "tooldata" else wobjs
            if dm.group(2) not in target:
                target.append(dm.group(2))
            continue
        rm = _ROUTINE.match(code)
        if rm and current is None:
            kind = {"proc": "procedure", "func": "function", "trap": "trap"}[rm.group(1).lower()]
            current = (RobotProgram(name=rm.group(3), kind=kind), [])
            routines.append(current)
            continue
        if current is not None and _ROUTINE_END.match(code):
            current = None
            continue
        if current is not None:
            current[1].append(line)
            if code.strip():
                current[0].line_count += 1

    defined = {p.name.lower(): p.name for p, _ in routines}
    io: dict[str, IOSignal] = {}
    all_calls: set[str] = set()
    for prog, body in routines:
        calls: set[str] = set()
        sigs: set[str] = set()
        for raw in body:
            c = raw.strip()
            if c.startswith("!") and c[1:].strip():
                prog.comments.append(c[1:].strip())

        def use(name: str, kind: str) -> None:
            key = name.lower()
            sig = io.get(key)
            if sig is None:
                sig = io[key] = IOSignal(name=name, kind=kind, direction=direction_of(kind))
            if prog.name not in sig.used_by:
                sig.used_by.append(prog.name)
            sigs.add(sig.name)

        for stmt in _statements("\n".join(body)):
            for fn, sig in _IO_FUNC.findall(stmt):
                use(sig, _IO_FUNC_KIND[fn.lower()])
            sm = _STATEMENT.match(stmt)
            if not sm:
                continue
            word, sep, args = sm.group(1), sm.group(2), sm.group(3)
            low = word.lower()
            if args.startswith(":="):
                continue  # assignment
            if low in _MOTION:
                prog.motion_count += 1
            if low in _IO_INSTR:
                sig = _first_positional(args)
                if sig:
                    use(sig, _IO_INSTR[low])
                continue
            if low in _BUILTIN:
                continue
            if args and not sep and not args.startswith("\\"):
                continue  # e.g. a function call expression, not a procedure call statement
            calls.add(defined.get(low, word))
        prog.calls = sorted(calls)
        prog.io = sorted(sigs)
        all_calls.update(calls)

    summary.programs = [p for p, _ in routines]
    summary.io = [io[k] for k in io]  # first-use order reads like the program
    summary.called_routines = sorted(all_calls)
    summary.tools, summary.work_objects = tools, wobjs
    return RobotResult(document_kind=KIND, summary=summary, warnings=warnings)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def parse_abb_system(data: bytes | str) -> RobotResult:
    """Parse an ABB system summary XML into the controller Device, its I/O devices and facts.

    Accepted shape (attributes or element text): Controller(Name, ControllerType, SerialNumber),
    RobotWare(Version), Robot(Type), IODevice(Name, Product). Parsed with defusedxml only.
    """
    raw = data.encode("utf-8") if isinstance(data, str) else data
    decode_text(raw, "ABB system summary")  # size, empty and binary checks
    try:
        root = SafeET.fromstring(raw)
    except (DefusedXmlException, SafeET.ParseError) as exc:
        raise RobotParseError(f"ABB system summary is not readable XML: {type(exc).__name__}") from exc
    summary = RobotProgramSummary(vendor=VENDOR)
    boards: list[tuple[str, Optional[str]]] = []

    def first(*vals: Optional[str]) -> Optional[str]:
        return next((v.strip() for v in vals if v and v.strip()), None)

    for el in root.iter():
        tag = _local(el.tag)
        a = {k.lower(): v for k, v in el.attrib.items()}
        text = (el.text or "").strip() or None
        if tag == "controller":
            summary.robot_name = summary.robot_name or first(a.get("name"))
            summary.controller_model = summary.controller_model or first(
                a.get("controllertype"), a.get("type"), a.get("model"))
            summary.serial_number = summary.serial_number or first(a.get("serialnumber"))
        elif tag in ("controllertype", "controllermodel"):
            summary.controller_model = summary.controller_model or text
        elif tag in ("systemname", "controllername"):
            summary.robot_name = summary.robot_name or text
        elif tag in ("robotware", "robotwareversion", "systemversion"):
            summary.software_version = summary.software_version or first(a.get("version"), text)
        elif tag in ("robot", "robottype", "mechanicalunit"):
            summary.robot_model = summary.robot_model or first(a.get("type"), a.get("model"), text)
        elif tag in ("iodevice", "iounit"):
            product = first(a.get("product"), a.get("type"), text)
            name = first(a.get("name"))
            if product:
                boards.append((product, name))
    if not (summary.controller_model or summary.software_version or summary.robot_model):
        raise RobotParseError("Not an ABB system summary: no Controller, RobotWare or Robot entries")
    devices, warnings = controller_devices(VENDOR, summary, boards)
    return RobotResult(document_kind=KIND, summary=summary, devices=devices, warnings=warnings)
