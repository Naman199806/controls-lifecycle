"""Schemas for POST /migration/plan (AI explains; the rules engine decides)."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field
from rules import Verdict

from .common import DeviceIn
from .verdict import CandidateIn, VerdictContextIn


class MigrationPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    installed: DeviceIn
    candidates: list[CandidateIn] = Field(min_length=1, max_length=20)
    context: Optional[VerdictContextIn] = None
    logic_refs: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)
    matches: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)


class RankedOptionOut(BaseModel):
    candidate: str
    verdict: Verdict
    spares: int = 0
    program_refs: list[dict[str, Any]] = Field(default_factory=list)


class MigrationPlanResponse(BaseModel):
    ranked: list[RankedOptionOut]
    plan_markdown: str
    warnings: list[str] = Field(default_factory=list)
