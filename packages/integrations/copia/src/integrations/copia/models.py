"""What the Copia adapter hands to the rest of the app, whichever source (real API or fake) it came from."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Optional, Protocol

ObjectKind = Literal["device", "repo"]


@dataclass(frozen=True)
class CopiaObject:
    """Something in Copia a person can map to one of our machines.

    * ``device``: a DeviceLink device (a PLC or controller Copia backs up). Its project's finished job
      runs carry the program files, so new backups become PLC versions.
    * ``repo``: a source-control repository. Copia documents commits (message, author, link) but no
      file download for a commit, so a repo link records revisions without a program file.
    """
    kind: ObjectKind
    ref: str                                   # stable key: "device:<site>/<id>" or "repo:<name>"
    name: str
    site: Optional[str] = None
    project_id: Optional[int] = None
    repo_name: Optional[str] = None
    description: Optional[str] = None
    detail: dict[str, Any] = field(default_factory=dict)   # device type, project name, criticality


@dataclass(frozen=True)
class ProgramFile:
    filename: str
    data: bytes = field(repr=False)


@dataclass(frozen=True)
class CopiaRevision:
    """One new revision of a mapped object."""
    object_ref: str
    revision: str                              # commit SHA, or "run:<id>" when the run made no commit
    message: Optional[str] = None              # Copia's commit message
    author: Optional[str] = None               # commit author name
    committed_at: Optional[datetime] = None
    url: Optional[str] = None                  # "view in Copia": the commit page (html_url)
    job_run_id: Optional[str] = None
    program: Optional[ProgramFile] = None      # the L5X from the backup, when there is one
    skipped: Optional[str] = None              # why there is no program file

    @property
    def short(self) -> str:
        return self.revision[:12] if not self.revision.startswith("run:") else self.revision


class CopiaSource(Protocol):
    """The adapter interface. `CopiaClient` reads Copia's API; `FakeCopia` serves tests and demos."""

    def list_objects(self) -> list[CopiaObject]: ...

    def new_revisions(self, obj: CopiaObject, last_seen: Optional[str],
                      since: Optional[datetime] = None) -> list[CopiaRevision]: ...


__all__ = ["CopiaObject", "CopiaRevision", "CopiaSource", "ObjectKind", "ProgramFile"]
