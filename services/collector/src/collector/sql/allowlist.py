"""The site's allow list: the only queries the collector will run, by name. Written by plant IT, kept on site.

    [queries.assets]
    sql = "SELECT AssetNum AS ASSETNUM, Description AS DESCRIPTION FROM dbo.Assets WHERE SiteId = :site"
    entity = "assets"            # which migration entity the rows feed
    params = ["site"]            # every parameter must be listed, none may be extra
    max_rows = 50000
    description = "Equipment master behind the maintenance Power BI report"

Every entry is checked SELECT-only when the list loads, so a bad entry fails at start-up, not at night.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .errors import SqlNotAllowedError
from .guard import assert_select_only, normalize

MAX_ROWS = 50_000
_NAME = re.compile(r"^[a-z0-9_]{1,64}$")


@dataclass(frozen=True)
class AllowedQuery:
    name: str
    sql: str
    entity: str
    params: tuple[str, ...] = ()
    max_rows: int = MAX_ROWS
    description: str = ""


class AllowList:
    def __init__(self, queries: list[AllowedQuery]):
        self._by_name = {q.name: q for q in queries}
        self._by_text = {normalize(q.sql): q for q in queries}

    @classmethod
    def from_mapping(cls, data: Mapping[str, Mapping[str, Any]]) -> "AllowList":
        out = []
        for name, spec in data.items():
            if not _NAME.match(name):
                raise SqlNotAllowedError(f"query name {name!r} must be lower-case letters, digits and _")
            sql = str(spec.get("sql", ""))
            assert_select_only(sql)
            max_rows = int(spec.get("max_rows", MAX_ROWS))
            if not 1 <= max_rows <= 1_000_000:
                raise SqlNotAllowedError(f"max_rows of {name!r} must be 1 to 1000000")
            out.append(AllowedQuery(name=name, sql=sql, entity=str(spec.get("entity", "")),
                                    params=tuple(spec.get("params", ())), max_rows=max_rows,
                                    description=str(spec.get("description", ""))))
        return cls(out)

    @classmethod
    def from_toml(cls, path: str | Path) -> "AllowList":
        with open(path, "rb") as f:
            data = tomllib.load(f)
        return cls.from_mapping(data.get("queries", {}))

    def names(self) -> list[str]:
        return sorted(self._by_name)

    def get(self, name: str) -> AllowedQuery:
        q = self._by_name.get(name)
        if q is None:
            raise SqlNotAllowedError(f"query {name!r} is not on the allow list", details={"allowed": self.names()})
        return q

    def match(self, sql: str) -> AllowedQuery:
        """The allow-listed entry whose text this is (whitespace aside), or SqlNotAllowedError."""
        q = self._by_text.get(normalize(sql))
        if q is None:
            raise SqlNotAllowedError("this query is not on the allow list; add it there (plant IT) first")
        return q


__all__ = ["AllowList", "AllowedQuery", "MAX_ROWS"]
