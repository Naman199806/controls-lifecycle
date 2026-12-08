"""HMI alarm types: alarm map rows (from HMI configuration exports) and alarm log entries. Read-only copies."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

from parser.core.errors import AppError

Trigger = Literal["bit", "value", "digital", "analog"]
TRIGGERS: tuple[str, ...] = ("bit", "value", "digital", "analog")
ConfigFormat = Literal["factorytalk_view", "factorytalk_ae", "wincc", "weintek", "proface", "generic"]
LogState = Literal["active", "cleared", "ack"]

MAX_ALARMS = 20_000                  # rows per alarm configuration file
MAX_LOG_ROWS = 200_000               # rows per alarm history file
MAX_TEXT = 500
MAX_NUMBER = 100
MAX_TAG = 200
MAX_BIT = 63


class HmiParseError(AppError, ValueError):
    """The file cannot be read as an HMI alarm configuration or alarm log (row problems go to `bad_rows`)."""
    code = "PARSER_HMI_INVALID"


@dataclass(frozen=True)
class AlarmDef:
    """One alarm from an HMI configuration export.

    * ``bit``: the alarm is bit ``bit`` of the word/DINT ``tag`` (or the boolean ``tag`` when bit is None).
    * ``value``: the alarm is active while ``tag`` equals ``trigger_value``.
    * ``digital``: FactoryTalk A&E digital alarm on a boolean ``tag``; ``trigger_value`` is the condition
      (InputTrue / InputFalse).
    * ``analog``: level alarm; decoded by the HMI or server (A&C events), never from limits here.
    ``number`` is the alarm number (or name) as the HMI shows it; ``fault_code`` defaults to it.
    """
    number: str
    text: str
    tag: Optional[str]
    bit: Optional[int]
    trigger: str = "bit"
    trigger_value: Optional[str] = None
    severity: Optional[int] = None
    source_row: int = 0              # 1-based line (CSV) or element position (XML)
    fault_code: str = ""

    def __post_init__(self) -> None:
        if not self.fault_code:
            object.__setattr__(self, "fault_code", self.number)


@dataclass
class AlarmMapResult:
    format: str
    alarms: list[AlarmDef] = field(default_factory=list)
    bad_rows: list[dict] = field(default_factory=list)       # [{row, reason}]
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AlarmLogEntry:
    ts: datetime                     # UTC, aware
    number: Optional[str]
    text: str
    state: str                       # active | cleared | ack
    source_row: int


@dataclass
class AlarmLog:
    format: str
    entries: list[AlarmLogEntry] = field(default_factory=list)   # file order
    bad_rows: list[dict] = field(default_factory=list)
    naive_times: bool = False        # True when the file had no UTC offset and no tz was given (read as UTC)


@dataclass(frozen=True)
class AlarmInterval:
    number: Optional[str]
    text: str
    start: datetime
    end: Optional[datetime]          # None: still active at the end of the file
    source_row: int

    @property
    def duration_s(self) -> Optional[int]:
        return None if self.end is None else int((self.end - self.start).total_seconds())


__all__ = [
    "AlarmDef", "AlarmInterval", "AlarmLog", "AlarmLogEntry", "AlarmMapResult", "ConfigFormat", "HmiParseError",
    "LogState", "MAX_ALARMS", "MAX_BIT", "MAX_LOG_ROWS", "MAX_NUMBER", "MAX_TAG", "MAX_TEXT", "TRIGGERS", "Trigger",
]
