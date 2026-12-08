"""Read FANUC ASCII program exports (.LS) and controller summaries (SUMMARY.DG / VERSION.DG).

Only text exports are read. Compiled .TP programs and image backups are binary and refused.
Read-only: nothing here talks to a controller.

.LS layout (as written by the controller's ASCII export, see FANUC "Teach Pendant Program"
listing format): `/PROG name`, `/ATTR` (COMMENT = "..."), `/MN` numbered instruction lines
`  12:  DO[102:GRIPPER_CLOSE]=ON ;`, `/POS` position data, `/END`.
"""
from __future__ import annotations

import re
from typing import Optional

from parser.core.catalog import normalize_catalog_number
from parser.core.device import Device

from .common import RobotParseError, decode_text, direction_of
from .model import IOSignal, RobotProgram, RobotProgramSummary, RobotResult

VENDOR = "FANUC"
KIND = "fanuc_ls"

_PROG = re.compile(r"^\s*/PROG\s+(\S+)", re.MULTILINE)
_COMMENT_ATTR = re.compile(r'^\s*COMMENT\s*=\s*"([^"]*)"', re.MULTILINE)
_LINE = re.compile(r"^\s*(\d+):(.*)$")
_MOTION = re.compile(r"^\s*[JLCA]\s+(P|PR)\[")
_IO = re.compile(r"\b(DI|DO|RI|RO|GI|GO|AI|AO|UI|UO|SI|SO|WI|WO)\[(\d+)(?::([^\]]*))?\]")
_CALL = re.compile(r"\b(?:CALL|RUN)\s+([A-Za-z_][A-Za-z0-9_]*)")
_UFRAME = re.compile(r"\bUFRAME_NUM\s*=\s*(\d+)")
_UTOOL = re.compile(r"\bUTOOL_NUM\s*=\s*(\d+)")
_STRING = re.compile(r"'[^']*'|\"[^\"]*\"")


def _strip_end(body: str) -> str:
    body = body.rstrip()
    return body[:-1].rstrip() if body.endswith(";") else body


def parse_fanuc_ls(data: bytes | str) -> RobotResult:
    """Parse one FANUC .LS program export into a RobotProgramSummary (no devices: logic, not hardware)."""
    text = decode_text(data, "FANUC program")
    m = _PROG.search(text)
    if not m:
        raise RobotParseError("Not a FANUC .LS export: no /PROG header")
    name = m.group(1)
    warnings: list[str] = []
    if not re.search(r"^\s*/END\b", text, re.MULTILINE):
        warnings.append("No /END line: the export may be truncated")

    comment = None
    attr = re.search(r"^\s*/ATTR\b(.*?)^\s*/(?:APPL|MN)\b", text, re.MULTILINE | re.DOTALL)
    if attr:
        c = _COMMENT_ATTR.search(attr.group(1))
        comment = c.group(1).strip() or None if c else None

    mn = re.search(r"^\s*/MN\b(.*?)(?=^\s*/(?:POS|END)\b|\Z)", text, re.MULTILINE | re.DOTALL)
    prog = RobotProgram(name=name, kind="program", comment=comment)
    io: dict[str, IOSignal] = {}
    calls: set[str] = set()
    frames: set[int] = set()
    tools: set[int] = set()
    for raw in (mn.group(1).splitlines() if mn else []):
        lm = _LINE.match(raw)
        if not lm:
            continue  # continuation (`    :  P[4] ...`) of the previous instruction
        prog.line_count += 1
        body = _strip_end(lm.group(2))
        stripped = body.strip()
        if stripped.startswith("!") or stripped.startswith("//") or stripped.startswith("--eg:"):
            prog.comments.append(stripped.lstrip("!/").removeprefix("-eg:").strip())
            continue
        if _MOTION.match(body):
            prog.motion_count += 1
        code = _STRING.sub("", body)
        for kind, idx, cmt in _IO.findall(code):
            key = f"{kind}[{int(idx)}]"
            sig = io.setdefault(key, IOSignal(name=key, kind=kind, direction=direction_of(kind)))
            if cmt.strip() and not sig.comment:
                sig.comment = cmt.strip()
            if name not in sig.used_by:
                sig.used_by.append(name)
        calls.update(_CALL.findall(code))
        frames.update(int(x) for x in _UFRAME.findall(code))
        tools.update(int(x) for x in _UTOOL.findall(code))

    if mn is None:
        warnings.append("No /MN section: program has no instructions")
    prog.calls = sorted(calls)
    prog.io = sorted(io)
    prog.user_frames = sorted(frames)
    prog.user_tools = sorted(tools)
    summary = RobotProgramSummary(vendor=VENDOR, programs=[prog], io=[io[k] for k in sorted(io)],
                                  called_routines=sorted(calls))
    return RobotResult(document_kind=KIND, summary=summary, warnings=warnings)


# Controller summary: "Key: value" lines. Keys vary by software edition, so several spellings map
# to one field. Unknown lines are ignored.
_KV = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 /_.\-]*?)\s*[:=]\s*(.+?)\s*$")
_KEYS = {
    "controller": "controller_model", "controller model": "controller_model",
    "controller type": "controller_model", "cabinet": "controller_model",
    "robot model": "robot_model", "robot type": "robot_model", "model": "robot_model",
    "software version": "software_version", "software edition": "software_version",
    "system software": "software_version", "version": "software_version",
    "robot name": "robot_name", "host name": "robot_name", "controller name": "robot_name",
    "f number": "serial_number", "f no": "serial_number", "serial number": "serial_number",
    "i/o board": "board", "io board": "board", "board": "board",
}


def _board(value: str) -> tuple[str, Optional[str]]:
    m = re.match(r"^(\S+)\s*(?:\((.*)\))?", value)
    return (m.group(1), (m.group(2) or "").strip() or None) if m else (value, None)


def parse_fanuc_summary(data: bytes | str) -> RobotResult:
    """Parse a FANUC controller summary into the controller Device, its I/O boards and the summary facts."""
    text = decode_text(data, "FANUC controller summary")
    summary = RobotProgramSummary(vendor=VENDOR)
    boards: list[tuple[str, Optional[str]]] = []
    found = False
    for line in text.splitlines():
        m = _KV.match(line)
        if not m:
            continue
        field_name = _KEYS.get(" ".join(m.group(1).lower().split()))
        if field_name is None:
            continue
        found = True
        value = m.group(2).strip()
        if field_name == "board":
            boards.append(_board(value))
        elif getattr(summary, field_name) is None:
            setattr(summary, field_name, value)
    if not found:
        raise RobotParseError("Not a FANUC controller summary: no controller, model or software lines")
    devices, warnings = controller_devices(VENDOR, summary, boards)
    return RobotResult(document_kind=KIND, summary=summary, devices=devices, warnings=warnings)


def controller_devices(vendor: str, summary: RobotProgramSummary,
                       boards: list[tuple[str, Optional[str]]]) -> tuple[list[Device], list[str]]:
    """The controller and its I/O boards as Devices. No controller model, no controller device."""
    warnings: list[str] = []
    prefix = summary.robot_name or vendor
    ctl_name = f"{prefix} controller"
    devices: list[Device] = []
    if summary.controller_model:
        base, series = normalize_catalog_number(summary.controller_model)
        devices.append(Device(name=ctl_name, catalog_number=base, series=series,
                              raw_catalog_number=summary.controller_model, vendor=vendor,
                              firmware=summary.software_version, parent=None, slot=None, address=None,
                              keying=None, is_controller=True))
    else:
        warnings.append("No controller model in the summary: controller device not created")
    for catalog, label in boards:
        base, series = normalize_catalog_number(catalog)
        devices.append(Device(name=f"{prefix} {label or catalog}", catalog_number=base, series=series,
                              raw_catalog_number=catalog, vendor=vendor, firmware=None,
                              parent=ctl_name if summary.controller_model else None, slot=None,
                              address=None, keying=None))
    return devices, warnings
