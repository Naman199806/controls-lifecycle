"""How an upload's numbers and dates are read (brief 394): what the request says, else what was kept for this file
format (the reader and its header row). A choice is kept when the file is imported, never by a preview."""
from __future__ import annotations

import hashlib
import re
from typing import Any, Iterable, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .db import tenant_db


class ReadingOut(BaseModel):
    """A column that could be read both ways: ``example`` reads as ``value``; the switch would make it ``other``."""
    column: str
    kind: Literal["number", "date"]
    chosen: Literal[".", ",", "month_first", "day_first"]
    source: str = Field(description="choice, column, mixed, hint or default")
    example: str
    value: str = Field(description="a plain number or an ISO date")
    other: str


def readings_out(readings: Iterable[Any]) -> list[ReadingOut]:
    return [ReadingOut(column=r.column, kind=r.kind, chosen=r.chosen, source=r.source, example=r.example,
                       value=r.value, other=r.other) for r in readings]


def format_key(reader: str, headers: Iterable[str]) -> str:
    names = "|".join(re.sub(r"\W", "", h.casefold()) for h in headers)
    return f"{reader}:{hashlib.sha256(names.encode()).hexdigest()[:32]}"


def csv_headers(data: bytes) -> list[str]:
    first = data[:4096].decode("utf-8-sig", errors="replace").splitlines()
    return re.split(r"[,;\t|]", first[0]) if first else []


def decimal_field(fields: dict[str, str]) -> Optional[str]:
    mark = (fields.get("decimal") or "").strip() or None
    if mark not in (None, ".", ","):
        raise HTTPException(422, 'decimal is "." or ","')
    return mark


def with_kept(principal: Any, key: str, opts: dict[str, Any]) -> dict[str, Any]:
    """``opts`` (with ``decimal`` and ``day_first``) filled in from what was kept for this format."""
    from store import reading_choices

    try:
        with tenant_db(principal) as s:
            decimal, order = reading_choices.get(s, key)
    except HTTPException:     # no database, or a key with no owner: nothing is kept for it, the file still reads
        return dict(opts)
    out = dict(opts)
    out["decimal"] = out.get("decimal") or decimal
    if out.get("day_first") is None and order:
        out["day_first"] = order == "day_first"
    return out


def keep(s: Any, key: str, asked: dict[str, Any]) -> None:
    """Keep what this request itself picked."""
    from store import reading_choices

    day_first = asked.get("day_first")
    reading_choices.save(s, key, decimal=asked.get("decimal"),
                         date_order=None if day_first is None else "day_first" if day_first else "month_first")
