"""Pydantic models: rule data (YAML) and engine inputs/outputs."""

from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from parser.core.catalog import normalize_catalog_number

from .firmware import FirmwareParseError, parse_firmware

VerdictResult = Literal["compatible", "not_compatible", "needs_review"]


def normalize_keying(value: Optional[str]) -> Optional[str]:
    """'Exact Match', 'ExactMatch', 'exact_match' -> 'exactmatch'."""
    if value is None:
        return None
    return "".join(ch for ch in value.lower() if ch.isalnum()) or None


def _base_catalog(value: str) -> str:
    base, series = normalize_catalog_number(value)
    if series is not None:
        raise ValueError(f"catalog {value!r} carries a series; put the series in its own field")
    return base


def _series(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip().upper()
    if len(text) != 1 or not text.isalpha():
        raise ValueError(f"series must be a single letter, got {value!r}")
    return text


def _check_firmware(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    try:
        parse_firmware(value)
    except FirmwareParseError as exc:
        raise ValueError(str(exc)) from exc
    return str(value)


BaseCatalog = Annotated[str, AfterValidator(_base_catalog)]
Series = Annotated[str, AfterValidator(_series)]
FirmwareStr = Annotated[str, AfterValidator(_check_firmware)]
KeyingStr = Annotated[str, AfterValidator(normalize_keying)]


# --------------------------------------------------------------------------- rule data


class _RuleBase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    vendor: str = Field(min_length=1)
    source_url: HttpUrl
    source_note: str = Field(min_length=1)
    description: Optional[str] = None

    @field_validator("source_note")
    @classmethod
    def _note_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("source_note must not be blank")
        return v.strip()


class SeriesSubstitutionRule(_RuleBase):
    """Same base catalog, installed series -> one of the allowed candidate series."""

    kind: Literal["series_substitution"]
    catalog: BaseCatalog
    from_series: Series
    to_series: list[Series] = Field(min_length=1)
    min_controller_firmware: Optional[FirmwareStr] = None
    min_candidate_firmware: Optional[FirmwareStr] = None



class FirmwareRequirementRule(_RuleBase):
    """Candidate module requires controller firmware >= min_controller_firmware."""

    kind: Literal["firmware_requirement"]
    catalog: BaseCatalog
    series: Optional[Series] = None  # None: applies to every series of the catalog
    min_controller_firmware: FirmwareStr



KeyingAction = Literal["needs_review", "not_compatible", "allow", "allow_newer"]


class KeyingRule(_RuleBase):
    """What a series/firmware change means under a given electronic keying state.

    on_change:
      needs_review   -> flag for a human (default for Exact Match)
      not_compatible -> refuse
      allow          -> no keying objection (e.g. Disabled)
      allow_newer    -> no objection if candidate series and firmware are not older than
                        the installed ones, otherwise needs_review (e.g. Compatible Module)
    """

    kind: Literal["keying"]
    keying: KeyingStr
    on_change: KeyingAction
    catalog: Optional[BaseCatalog] = None  # None: every module of this vendor



class SuccessorLinkRule(_RuleBase):
    """Documented successor. Not proof of drop-in on its own."""

    kind: Literal["successor_link"]
    catalog: BaseCatalog
    successor_catalog: BaseCatalog



Rule = Annotated[
    Union[SeriesSubstitutionRule, FirmwareRequirementRule, KeyingRule, SuccessorLinkRule],
    Field(discriminator="kind"),
]


class RuleFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    data_version: str = Field(min_length=1)
    synthetic: bool
    rules: list[Rule] = Field(default_factory=list)


# --------------------------------------------------------------------------- engine I/O


class CandidatePart(BaseModel):
    """The part someone proposes to install. catalog_number may include the series."""

    model_config = ConfigDict(extra="forbid")

    catalog_number: str
    series: Optional[str] = None
    firmware: Optional[str] = None
    vendor: Optional[str] = None

    @model_validator(mode="after")
    def _normalize(self) -> "CandidatePart":
        base, embedded = normalize_catalog_number(self.catalog_number)
        series = _series(self.series) if self.series else None
        if embedded and series and embedded != series:
            raise ValueError(
                f"series {series!r} contradicts catalog number {self.catalog_number!r}"
            )
        object.__setattr__(self, "catalog_number", base)
        object.__setattr__(self, "series", series or embedded)
        return self


class Context(BaseModel):
    model_config = ConfigDict(extra="forbid")

    controller_firmware: Optional[str] = None
    controller_catalog: Optional[str] = None


class Citation(BaseModel):
    rule_id: str
    source_url: str
    source_note: str
    synthetic: bool = False


class Verdict(BaseModel):
    result: VerdictResult
    reasons: list[str] = Field(default_factory=list)
    rule_ids: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
