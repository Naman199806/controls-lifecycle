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
    source: str


def _pct(num: float, den: float) -> Optional[float]:
    return None if not den else round(100.0 * num / den, 1)


DEFS = [
    KpiDef("quality_rate", "Quality rate", "%", "Good count / total count", f"{ISO}: quality ratio"),
    KpiDef("first_pass_yield", "First pass yield", "%", "Parts good at first attempt / parts started",
           f"{ISO}: first pass yield ratio"),
]

COMPUTE = {
    "quality_rate": lambda d: _pct(d.get("good"), d.get("total")),
    "first_pass_yield": lambda d: _pct(d.get("first_pass_good"), d.get("started")),
}


def compute(key: str, data: dict) -> Optional[float]:
    return COMPUTE[key](data)
