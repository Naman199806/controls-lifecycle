"""Robot program, controller summary and alarm-log readers (FANUC, ABB). Text exports only.

Read-only toward robots: these functions read exported files; nothing connects to a controller.
Public names live here (parser.robots); see docs/parser-coverage.md for what is read.
"""
from __future__ import annotations

from pathlib import PurePath

from .abb import parse_abb_rapid, parse_abb_system
from .alarms import AlarmEvent, AlarmResult, looks_like_robot_alarm_csv, parse_robot_alarm_csv
from .common import RobotParseError
from .fanuc import parse_fanuc_ls, parse_fanuc_summary
from .model import IOSignal, RobotProgram, RobotProgramSummary, RobotResult

# Extension -> reader. ".csv" is only routed here when looks_like_robot_alarm_csv() says so,
# and ".xml" only for an ABB system summary (callers sniff first; see parse_robot_file).
ROBOT_EXTENSIONS = (".ls", ".dg", ".mod", ".modx", ".sys")
DOCUMENT_KINDS = ("fanuc_ls", "abb_rapid", "robot_alarm_csv")


def parse_robot_file(filename: str, data: bytes) -> RobotResult | AlarmResult:
    """Parse a robot export by file extension (.ls .dg .mod .modx .sys, ABB summary .xml, alarm .csv)."""
    ext = PurePath(filename).suffix.lower()
    if ext == ".ls":
        return parse_fanuc_ls(data)
    if ext == ".dg":
        return parse_fanuc_summary(data)
    if ext in (".mod", ".modx", ".sys"):
        return parse_abb_rapid(data, filename=filename)
    if ext == ".xml":
        return parse_abb_system(data)
    if ext == ".csv":
        return parse_robot_alarm_csv(data)
    raise RobotParseError(f"Unsupported robot file type {ext or '(none)'}", details={"extension": ext})


__all__ = [
    "AlarmEvent", "AlarmResult", "DOCUMENT_KINDS", "IOSignal", "ROBOT_EXTENSIONS", "RobotParseError",
    "RobotProgram", "RobotProgramSummary", "RobotResult", "looks_like_robot_alarm_csv",
    "parse_abb_rapid", "parse_abb_system", "parse_fanuc_ls", "parse_fanuc_summary",
    "parse_robot_alarm_csv", "parse_robot_file",
]
