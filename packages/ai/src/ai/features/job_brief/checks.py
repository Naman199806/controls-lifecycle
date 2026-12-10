"""Shared post-checks for the job brief and the job summary (brief 155). Fixed rules, no LLM."""
from __future__ import annotations

import json
import re
from typing import Iterable, Optional

SUPPORTED = ("en", "es")
LANGUAGE_NAMES = {"en": "English", "es": "Spanish"}

_COMPAT = re.compile(r"\b(compatib\w*|drop-?in|safe to install|approved replacement|equivalent part|"
                     r"seguro de instalar|reemplazo aprobado)\b", re.I)
_SAFETY = re.compile(r"\b(bypass\w*|jumper\w*|defeat\w*|puente\w*|anul\w+ (la|el) (protecci|enclavamiento)|"
                     r"disabl\w+ the (guard|interlock|safety|light curtain|e-?stop)|"
                     r"(override|mute)\s+(the\s+)?(guard|interlock|safety|light curtain|e-?stop))", re.I)
_CONTROLLER = re.compile(r"\b((download|write|push|upload)\w*\b[^.]{0,40}\b(to|into) (the )?(plc|controller|robot|drive)"
                         r"|online edit\w*|edit\w* the (plc|robot) program online|escrib\w+ en (el )?(plc|controlador))",
                         re.I)
# Part numbers, fault codes, tags: a run with at least one letter and one digit joined by - / . (e.g. 1756-IF16, F-231).
_CODE = re.compile(r"\b(?=[A-Za-z0-9./-]*[A-Za-z])(?=[A-Za-z0-9./-]*\d)[A-Za-z0-9]+(?:[-/.][A-Za-z0-9]+)+\b")


def normalize_language(value: Optional[str]) -> str:
    """'es', 'es-MX' -> 'es'; anything unsupported -> 'en'."""
    base = (value or "").replace("_", "-").split("-")[0].strip().lower()
    return base if base in SUPPORTED else "en"


def clean(v: object, limit: int) -> str:
    if not isinstance(v, str):
        return ""
    return re.sub(r"\s+", " ", v).strip()[:limit]


def unsafe(text: str) -> Optional[str]:
    if _COMPAT.search(text):
        return "says a part is compatible or safe; only the rules engine decides that"
    if _SAFETY.search(text):
        return "safety: advises bypassing a guard, interlock or safety circuit"
    if _CONTROLLER.search(text):
        return "writes to a controller; this system is read-only toward the plant"
    return None


def _key(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def invented_codes(text: str, sources: Iterable[str]) -> list[str]:
    """Part numbers / codes in ``text`` that appear in none of ``sources`` (punctuation and case ignored)."""
    pool = _key(" ".join(sources))
    return [c for c in _CODE.findall(text) if _key(c) not in pool]


def parse_json(text: str, key: str) -> Optional[dict]:
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get(key), list):
        return None
    return data
