"""The live watch list on the collector side (brief 91): fetch it, turn it into read-only tag subscriptions.

    GET /collector/watchlist?machine_id=<uuid>     (API key with ingest:write)

returns the tags the platform wants watched on top of the configured map (a fault trace, the HMI view or
a person asked for them, brief 92). The collector reads them like any other tag: values go through the
existing POST /collector/samples under the tag name, so `store.live_watch.latest_values` reads them back.
Node ids come from a template ("ns=2;s={tag}"), since the platform knows tag names, not node ids.
Watch-list tags never replace configured tags, and they are capped. Read-only: nothing here writes to a PLC.
"""
from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Optional
from uuid import UUID

from collector.errors import CollectorConfigError

log = logging.getLogger("collector.watchlist")

MAX_WATCH_TAGS = 500


@dataclass(frozen=True)
class WatchTag:
    machine_id: UUID
    tag: str
    reason: str
    expires_at: Optional[datetime]


def fetch_watchlist(http: Any, machine_id: UUID) -> list[WatchTag]:
    """The machine's current watch list from the API, by tag."""
    r = http.get("/collector/watchlist", params={"machine_id": str(machine_id)})
    if r.status_code != 200:
        raise CollectorConfigError(f"watch list fetch failed with HTTP {r.status_code}",
                                   details={"status": r.status_code, "machine_id": str(machine_id)})
    out = []
    for x in r.json().get("items", [])[:MAX_WATCH_TAGS]:
        exp = x.get("expires_at")
        out.append(WatchTag(machine_id=UUID(str(machine_id)), tag=str(x["tag"]), reason=str(x.get("reason") or ""),
                            expires_at=datetime.fromisoformat(exp.replace("Z", "+00:00")) if exp else None))
    return out


def watch_tag_maps(watch: Iterable[WatchTag], template: str, configured: Iterable[Any] = ()) -> list[Any]:
    """`collector.opcua.config.TagMap`s for watch-list tags not configured already (by machine + tag name)."""
    from collector.opcua.alarms import node_for_tag
    from collector.opcua.config import TagMap

    have = {(str(t.machine_id), t.tag) for t in configured}
    out, seen = [], set()
    for w in watch:
        key = (str(w.machine_id), w.tag)
        if key in have or key in seen:
            continue
        seen.add(key)
        out.append(TagMap(node_id=node_for_tag(template, w.tag), machine_id=w.machine_id, tag=w.tag))
        if len(out) >= MAX_WATCH_TAGS:
            log.warning("watch list capped", extra={"max": MAX_WATCH_TAGS})
            break
    return out


def with_watchlist(cfg: Any, watch: Iterable[WatchTag], template: str) -> Any:
    """A copy of an OpcuaConfig whose tags include the watch-list tags (configured tags first)."""
    extra = watch_tag_maps(watch, template, cfg.tags)
    return dataclasses.replace(cfg, tags=tuple(cfg.tags) + tuple(extra)) if extra else cfg


class WatchlistSync:
    """Refresh the watch list for some machines; `changed` tells the collector to resubscribe."""

    def __init__(self, http: Any, machine_ids: Iterable[UUID]) -> None:
        self.http = http
        self.machine_ids = [UUID(str(m)) for m in machine_ids]
        self.current: list[WatchTag] = []

    def refresh(self) -> bool:
        """Fetch every machine's list; True when the set of (machine, tag) changed. A failed fetch keeps the
        last list (logged), so an API outage never drops subscriptions."""
        got: list[WatchTag] = []
        for m in self.machine_ids:
            try:
                got += fetch_watchlist(self.http, m)
            except Exception as exc:  # noqa: BLE001 - keep the last good list
                log.warning("watch list refresh failed", extra={"machine_id": str(m), "error": type(exc).__name__})
                return False
        before = {(w.machine_id, w.tag) for w in self.current}
        self.current = got
        return before != {(w.machine_id, w.tag) for w in got}


__all__ = ["MAX_WATCH_TAGS", "WatchTag", "WatchlistSync", "fetch_watchlist", "watch_tag_maps", "with_watchlist"]
