"""Keyset (cursor) pagination. Cursors are opaque base64url JSON of the last row's sort key."""
from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

from .errors import StoreInvalidCursor

T = TypeVar("T")

DEFAULT_LIMIT = 50
MAX_LIMIT = 500


@dataclass(frozen=True)
class Page(Generic[T]):
    items: list[T] = field(default_factory=list)
    next_cursor: str | None = None


def encode_cursor(kind: str, key: list[Any]) -> str:
    raw = json.dumps({"k": kind, "v": [str(x) for x in key]}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(kind: str, cursor: str | None) -> list[str] | None:
    if cursor is None:
        return None
    try:
        pad = "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(cursor + pad))
        if data["k"] != kind or not isinstance(data["v"], list):
            raise ValueError
        return [str(x) for x in data["v"]]
    except (ValueError, KeyError, TypeError, binascii.Error, json.JSONDecodeError) as e:
        raise StoreInvalidCursor("invalid pagination cursor", details={"list": kind}) from e


def clamp_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(int(limit), MAX_LIMIT))
