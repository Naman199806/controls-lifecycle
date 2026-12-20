"""Shared shapes for live alerts (brief 290). Pure data, no I/O, no clock."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

Department = Literal["maintenance", "production", "quality"]
Kind = Literal["long_stop", "oee_below_target", "repeat_fault", "tag_quiet"]

KINDS: tuple[str, ...] = ("long_stop", "oee_below_target", "repeat_fault", "tag_quiet")
LABELS = {"long_stop": "Stopped longer than usual", "oee_below_target": "OEE below the shift target",
          "repeat_fault": "Same fault again", "tag_quiet": "Tag gone quiet"}
# maintenance gets faults, production gets rate, quality gets rejects (brief 290, point 2)
DEPARTMENT_FOR = {"long_stop": "maintenance", "repeat_fault": "maintenance", "tag_quiet": "maintenance",
                  "oee_below_target": "production"}
REJECT_DEPARTMENT = "quality"


@dataclass(frozen=True)
class Source:
    """Where a threshold comes from. Every alert carries one, so nobody has to guess why it fired."""
    id: str
    text: str


@dataclass(frozen=True)
class Candidate:
    """One rule hit, before routing and quieting."""
    kind: str
    line_id: str
    cause_key: str                     # what the alert is about: machine + reason, or the tag; one alert per cause per hour
    at: datetime
    machine_id: Optional[str]
    title: str
    value: float                       # the number that tripped the rule
    threshold: float                   # what it was compared with
    unit: str
    why: str                           # one sentence: the rule, the number, the threshold
    source: Source
    link: str
    department: str = "maintenance"
    detail: dict = field(default_factory=dict)

    @property
    def group_key(self) -> str:
        return f"{self.kind}:{self.line_id}:{self.cause_key}"
