"""What a historian can give the collector beyond live values: the tag list with its metadata, and recorded history in pages.

`HistoryReader` is deliberately NOT a `Source` (no subscribe, no polling): backfill pulls a date range in pages and hands the
values to the edge buffer. Every reader sits on a GET-only (or read-query-only) client, so there is no write to reach.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from collector.sources.base import Value


@dataclass(frozen=True, slots=True)
class HistorianTag:
    """One historian tag as the mapping step sees it: the address a reader uses, a readable path, and its metadata."""
    address: str
    name: str                              # the readable path, e.g. "Filler3.State" or "Plant1.Line1.Filler3.State"
    description: Optional[str] = None
    units: Optional[str] = None
    data_type: Optional[str] = None        # the historian's own type name (Float32, Digital, Int32, ...)


class HistoryReader(ABC):
    """Read-only history. Subclasses implement `tags` and `read_page`; nothing else is public."""

    kind = ""

    @abstractmethod
    def tags(self) -> list[HistorianTag]:
        """What can be mapped (bounded: at most MAX_BROWSE tags)."""

    @abstractmethod
    def read_page(self, address: str, start: datetime, end: datetime, limit: int) -> list[Value]:
        """Recorded values with start <= ts < end, oldest first, at most `limit`. Bad-quality values are returned with
        good=False so the caller counts them; they are never turned into a number."""

    def close(self) -> None:
        """Release the connection."""


__all__ = ["HistorianTag", "HistoryReader"]
