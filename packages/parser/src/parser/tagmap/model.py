"""Types for tag-mapping suggestions (brief 281). Plain dataclasses, no I/O."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

ROLES = ("run_state", "good_count", "fault_code", "cycle_complete", "e_stop")


@dataclass(frozen=True)
class TagRecord:
    """One PLC tag as read from a program export. `address` is what a collector reads (e.g. Program:Main.Run)."""
    address: str
    name: str                        # leaf name used for matching, e.g. "Running" for Filler.Running
    data_type: Optional[str]
    description: Optional[str] = None
    machine: str = ""                # the program / station / tag table the tag belongs to
    path: str = ""                   # full dotted name, e.g. "Filler.Running"; defaults to name
    array: bool = False


@dataclass(frozen=True)
class Evidence:
    """Why a tag was proposed. `kind` is one of name | description | type | rung | udt. `source` cites where."""
    kind: str
    text: str
    source: str = ""                 # "MainProgram/Faults rung 3", "tag description", "UDT Motor.Running"
    weight: int = 0


@dataclass
class Candidate:
    address: str
    tag: str
    role: str
    score: int
    evidence: list[Evidence] = field(default_factory=list)
    data_type: Optional[str] = None
    polarity: Optional[str] = None   # e_stop only: "true_means_stopped" | "true_means_ok"
    notes: list[str] = field(default_factory=list)

    def why(self) -> str:
        return "; ".join(f"{e.text} ({e.source})" if e.source else e.text for e in self.evidence)


@dataclass
class MachineSuggestion:
    machine: str                     # program / station name in the export
    machine_id: Optional[str] = None  # installed-base id when the name matched one
    machine_name: Optional[str] = None
    roles: dict[str, list[Candidate]] = field(default_factory=dict)   # ranked best first

    def best(self, role: str) -> Optional[Candidate]:
        c = self.roles.get(role) or []
        return c[0] if c else None


@dataclass
class MappingSuggestions:
    source: str                      # controller / project name
    machines: list[MachineSuggestion] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
