"""Robot program summary types shared by the FANUC and ABB readers."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

from parser.core.device import Device


@dataclass
class IOSignal:
    name: str                       # "DI[101]" (FANUC) or "diPartPresent" (ABB)
    kind: str                       # DI, DO, RI, RO, GI, GO, AI, AO, UI, UO, SI, SO, WI, WO
    direction: str                  # "in" or "out", from the kind
    comment: Optional[str] = None   # FANUC inline comment, e.g. PART_PRESENT
    used_by: list[str] = field(default_factory=list)


@dataclass
class RobotProgram:
    name: str
    kind: str                       # program (FANUC .LS) | procedure | function | trap (ABB RAPID)
    comment: Optional[str] = None
    line_count: int = 0
    motion_count: int = 0
    calls: list[str] = field(default_factory=list)
    io: list[str] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)
    user_frames: list[int] = field(default_factory=list)   # FANUC UFRAME_NUM
    user_tools: list[int] = field(default_factory=list)    # FANUC UTOOL_NUM


@dataclass
class RobotProgramSummary:
    """What one robot file says: programs, I/O map, called routines and controller facts."""
    vendor: str                                   # "FANUC" or "ABB"
    programs: list[RobotProgram] = field(default_factory=list)
    io: list[IOSignal] = field(default_factory=list)
    called_routines: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)          # ABB tooldata
    work_objects: list[str] = field(default_factory=list)   # ABB wobjdata
    module: Optional[str] = None                  # ABB module name
    robot_name: Optional[str] = None
    controller_model: Optional[str] = None
    robot_model: Optional[str] = None
    software_version: Optional[str] = None
    serial_number: Optional[str] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["io_count"] = len(self.io)
        d["program_count"] = len(self.programs)
        return d


@dataclass
class RobotResult:
    document_kind: str                            # fanuc_ls | abb_rapid
    summary: RobotProgramSummary
    devices: list[Device] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def metadata(self) -> dict:
        """JSON stored on the document (document.metadata) for the machine page."""
        return {"kind": self.document_kind, **self.summary.to_dict()}

    def to_dict(self) -> dict:
        return {"document_kind": self.document_kind, "devices": [d.to_dict() for d in self.devices],
                "summary": self.summary.to_dict(), "warnings": list(self.warnings)}
