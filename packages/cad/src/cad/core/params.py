"""Typed, range-checked template parameters. Lengths are millimetres, angles degrees.

A template lists its ``ParamSpec``s; ``validate`` turns raw input (a form, an AI suggestion, stored JSON)
into a complete, normalised parameter dict or raises ``CadParamsInvalid`` listing every problem at once.
Unknown names are refused rather than ignored, so a typo never silently falls back to a default.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal, Mapping, Optional

from cad.errors import CadParamsInvalid

Kind = Literal["number", "integer", "choice"]
Unit = Literal["mm", "deg", "pcs", ""]


@dataclass(frozen=True)
class ParamSpec:
    name: str
    label: str
    kind: Kind
    default: Any
    unit: Unit = "mm"
    min: Optional[float] = None
    max: Optional[float] = None
    choices: tuple[str, ...] = ()
    help: str = ""
    step: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "kind": self.kind, "default": self.default,
                "unit": self.unit, "min": self.min, "max": self.max, "choices": list(self.choices),
                "help": self.help, "step": self.step}

    def check(self, value: Any) -> tuple[Any, Optional[str]]:
        """(normalised value, None) or (None, why it is refused)."""
        if self.kind == "choice":
            v = str(value).strip() if isinstance(value, (str, int, float)) and not isinstance(value, bool) else None
            if v not in self.choices:
                return None, f"must be one of {', '.join(self.choices)}"
            return v, None
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return None, "must be a number"
        try:
            num = float(value)
        except ValueError:
            return None, "must be a number"
        if not math.isfinite(num):
            return None, "must be a finite number"
        if self.kind == "integer":
            if not num.is_integer():
                return None, "must be a whole number"
            num = int(num)
        else:
            num = round(num, 3)
            num = int(num) if float(num).is_integer() else num
        unit = f" {self.unit}" if self.unit else ""
        if self.min is not None and num < self.min:
            return None, f"must be at least {self.min:g}{unit}"
        if self.max is not None and num > self.max:
            return None, f"must be at most {self.max:g}{unit}"
        return num, None


def validate(specs: tuple[ParamSpec, ...], raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """Complete, normalised parameters (defaults fill the gaps). Raises CadParamsInvalid with every error."""
    raw = dict(raw or {})
    by_name = {p.name: p for p in specs}
    errors: list[dict[str, str]] = []
    for name in sorted(set(raw) - set(by_name)):
        errors.append({"param": str(name), "message": "is not a parameter of this template"})
    out: dict[str, Any] = {}
    for p in specs:
        value = raw.get(p.name, p.default)
        if value is None:
            value = p.default
        got, why = p.check(value)
        if why:
            errors.append({"param": p.name, "message": f"{p.label} {why}"})
        else:
            out[p.name] = got
    if errors:
        msg = "; ".join(f"{e['param']}: {e['message']}" for e in errors[:5])
        raise CadParamsInvalid(f"Invalid parameters: {msg}", details={"errors": errors})
    return out


__all__ = ["Kind", "ParamSpec", "Unit", "validate"]
