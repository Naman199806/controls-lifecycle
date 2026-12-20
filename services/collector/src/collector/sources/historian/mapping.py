"""Map historian tags the same way PLC tags are mapped (brief 281): fixed naming rules, each suggestion with its evidence.

A historian has tag NAMES and a little metadata (a description, engineering units, a type), not a program. So the suggester
runs on those: `parser.tagmap.suggest_from_tags` scores the name and description for the five roles (run state, good count,
fault code, cycle complete, e-stop) and shows why. The machine is the folder-like segment before the tag's leaf name
(`Plant1.Line1.Filler3.State` -> machine `Filler3`, leaf `State`). No AI picks anything; a person confirms in the wizard.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional, Sequence

from parser.tagmap import MappingSuggestions, TagRecord, suggest_from_tags

from collector.sources.historian.reader import HistorianTag

_SEP = re.compile(r"[\\/.:]+")
_TYPES = {  # a historian's own type names, as the role rules know them
    "digital": "BOOL", "bool": "BOOL", "boolean": "BOOL", "bit": "BOOL",
    "int16": "INT", "int32": "DINT", "int64": "DINT", "int": "DINT", "integer": "DINT", "long": "DINT", "uint16": "INT",
    "uint32": "DINT", "float16": "REAL", "float32": "REAL", "float64": "REAL", "float": "REAL", "double": "REAL",
    "real": "REAL", "string": "STRING", "text": "STRING",
}


def split_name(name: str) -> tuple[str, str]:
    """(machine, leaf) from a historian tag path. A one-segment name has no machine ("")."""
    parts = [p.strip("[]") for p in _SEP.split(name.strip()) if p.strip("[]")]
    if not parts:
        return "", ""
    return (parts[-2] if len(parts) > 1 else ""), parts[-1]


def _dtype(raw: Optional[str]) -> Optional[str]:
    return _TYPES.get((raw or "").strip().lower()) if raw else None


def tag_records(tags: Iterable[HistorianTag]) -> list[TagRecord]:
    out = []
    for t in tags:
        machine, leaf = split_name(t.name)
        if not leaf:
            continue
        desc = " ".join(x for x in (t.description, f"[{t.units}]" if t.units else None) if x) or None
        out.append(TagRecord(address=t.address, name=leaf, data_type=_dtype(t.data_type), description=desc,
                             machine=machine or "(no machine in the tag name)", path=t.name))
    return out


def suggest_historian_mappings(tags: Sequence[HistorianTag], *, source: str = "historian",
                               machines: Sequence[dict] = ()) -> MappingSuggestions:
    """Role suggestions for historian tags. `machines` is the installed base ([{id, name}]) to tie machine names to."""
    return suggest_from_tags(tag_records(tags), source=source, machines=machines)


__all__ = ["split_name", "suggest_historian_mappings", "tag_records"]
