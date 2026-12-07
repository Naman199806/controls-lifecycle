"""Load and validate rule data YAML. Rules without a source are refused."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

import yaml
from pydantic import ValidationError

from .models import Rule, RuleFile
from parser import AppError

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


class RuleDataError(AppError, ValueError):
    """Rule data failed validation. Nothing from the offending file is loaded."""
    code = "RULES_DATA_INVALID"


@dataclass(frozen=True)
class LoadedRule:
    rule: Rule
    synthetic: bool
    data_version: str
    file: str


@dataclass(frozen=True)
class RuleSet:
    rules: tuple[LoadedRule, ...] = field(default_factory=tuple)

    def __len__(self) -> int:
        return len(self.rules)

    def ids(self) -> list[str]:
        return [r.rule.id for r in self.rules]


def load_rule_file(path: Path | str) -> list[LoadedRule]:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RuleDataError(f"{path.name}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise RuleDataError(f"{path.name}: expected a mapping with schema_version and rules")
    try:
        parsed = RuleFile.model_validate(raw)
    except ValidationError as exc:
        raise RuleDataError(f"{path.name}: {exc}") from exc
    return [LoadedRule(r, parsed.synthetic, parsed.data_version, path.name) for r in parsed.rules]


def load_rules(
    paths: Optional[Iterable[Path | str]] = None, *, include_synthetic: bool = False
) -> RuleSet:
    """Load rule files (default: every *.yaml under data/).

    Synthetic files are skipped unless include_synthetic=True: they exist for tests and demos,
    never for real verdicts.
    """
    files = [Path(p) for p in paths] if paths is not None else sorted(DATA_DIR.glob("*.yaml"))
    loaded: list[LoadedRule] = []
    seen: dict[str, str] = {}
    for path in files:
        for item in load_rule_file(path):
            if item.synthetic and not include_synthetic:
                continue
            if item.rule.id in seen:
                raise RuleDataError(
                    f"duplicate rule id {item.rule.id!r} in {path.name} and {seen[item.rule.id]}"
                )
            seen[item.rule.id] = path.name
            loaded.append(item)
    return RuleSet(tuple(loaded))


@lru_cache(maxsize=1)
def default_rules() -> RuleSet:
    """Production rules only (synthetic seed data excluded)."""
    return load_rules()
