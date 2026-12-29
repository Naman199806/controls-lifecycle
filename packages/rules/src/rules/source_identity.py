"""Who a live source says it is (brief 377): cleaned to plain text, and compared with what it said before.

Source of every rule: docs/connect/source-identity.md. Deterministic, no LLM. An identity is what the device claims; it
proves nothing and says nothing about safety or compatibility. A field missing on either side is never a change.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Mapping, Optional

TEXT_FIELDS = ("manufacturer", "product", "product_uri", "version", "serial", "certificate", "broker")
LIST_FIELDS = ("namespaces", "nodes")
#: what tells one device or server from another, in the order a person reads them
COMPARED = ("manufacturer", "product", "version", "serial", "certificate", "nodes", "broker")
MAX_TEXT = 120
MAX_LIST = 20

ANOTHER_DEVICE = "another_device"      # the serial number differs, or with no serial the certificate and the product do
SOFTWARE_UPDATED = "software_updated"  # only the version differs and the serial number or certificate stayed
CERTIFICATE = "certificate"            # the same serial number with another certificate
CHANGED = "changed"                    # something differs and nothing the source offers says whether it is the same one

_SPACES = re.compile(r"\s+")


def clean(value: Any) -> Optional[str]:
    """One short line of plain text out of whatever a source sent: bytes, control characters and length included."""
    if value is None or isinstance(value, (dict, list, bool)):
        return None
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value[:4 * MAX_TEXT]).decode("utf-8", "replace")
    # C: control, format (bidi overrides), surrogate and unassigned characters
    text = "".join(c for c in str(value)[:4 * MAX_TEXT] if c.isspace() or unicodedata.category(c)[0] != "C")
    return _SPACES.sub(" ", text).strip()[:MAX_TEXT] or None


def tidy(identity: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """Only the known fields, each cleaned; an empty result means the source offered nothing."""
    out: dict[str, Any] = {}
    doc = identity or {}
    for f in TEXT_FIELDS:
        v = clean(doc.get(f))
        if v:
            out[f] = v
    for f in LIST_FIELDS:
        got = doc.get(f)
        if isinstance(got, (list, tuple)):
            items = list(dict.fromkeys(x for x in (clean(v) for v in got[:5 * MAX_LIST]) if x))[:MAX_LIST]
            if items:
                out[f] = items
    return out


@dataclass(frozen=True)
class Change:
    kind: str
    fields: tuple[str, ...]


def _differs(field: str, a: Any, b: Any) -> bool:
    if not a or not b:
        return False
    if field == "nodes":                       # nodes announce themselves one by one: only a whole swap counts
        return not set(a) & set(b)
    return a != b


def compare(before: Mapping[str, Any], after: Mapping[str, Any]) -> Optional[Change]:
    """None when nothing that both sides offer differs."""
    fields = tuple(f for f in COMPARED if _differs(f, before.get(f), after.get(f)))
    if not fields:
        return None
    same = {f: bool(before.get(f)) and before.get(f) == after.get(f) for f in ("serial", "certificate")}
    other_product = "product" in fields or "manufacturer" in fields
    if "serial" in fields:
        kind = ANOTHER_DEVICE
    elif fields == ("version",) and (same["serial"] or same["certificate"]):
        kind = SOFTWARE_UPDATED
    elif same["serial"] and "certificate" in fields and not other_product:
        kind = CERTIFICATE
    elif not same["serial"] and "certificate" in fields and other_product:
        kind = ANOTHER_DEVICE
    else:
        kind = CHANGED
    return Change(kind, fields)


def merged(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    """With no change: what was known stays when the source leaves it out this time, and heard nodes add up."""
    out = {**before, **after}
    nodes = list(dict.fromkeys([*before.get("nodes", []), *after.get("nodes", [])]))[:MAX_LIST]
    if nodes:
        out["nodes"] = nodes
    return out


__all__ = ["ANOTHER_DEVICE", "CERTIFICATE", "CHANGED", "COMPARED", "Change", "LIST_FIELDS", "MAX_LIST", "MAX_TEXT",
           "SOFTWARE_UPDATED", "TEXT_FIELDS", "clean", "compare", "merged", "tidy"]
