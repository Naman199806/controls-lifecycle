"""Exercise 2 (SAMPLE data): a tiny KPI library. Edit this file, then run `make first-week N=2`."""
from dataclasses import dataclass
from typing import Optional

ISO = "ISO 22400-2:2014, Key performance indicators for manufacturing operations management"
RL = "Racklore definition"
ALLOWED_SOURCES = (ISO, RL)


@dataclass(frozen=True)
class KpiDef:
    key: str
    name: str
    unit: str
    formula_text: str
    source: str          # every KPI cites where its definition comes from


def _pct(num: float, den: float) -> Optional[float]:
    return None if not den else round(100.0 * num / den, 1)   # no data yet is None, never a guess


DEFS = [
    KpiDef("quality_rate", "Quality rate", "%", "Good count / total count", f"{ISO}: quality ratio"),
]

COMPUTE = {
    "quality_rate": lambda d: _pct(d.get("good"), d.get("total")),
}


def compute(key: str, data: dict) -> Optional[float]:
    return COMPUTE[key](data)
