"""Map OPC UA readings to live samples and machine-state changes, into the disk buffer.

* A tag node ([[opcua.tags]]) gives a sample per new reading: numbers and booleans (1.0 / 0.0) only;
  text, bad-status and non-finite readings are skipped and counted. The same reading twice (poll mode,
  unchanged source timestamp and value) is sent once.
* A state node ([[opcua.states]]) is classified by its rule table (`states.StateRule`); an event is
  buffered only when the state changes. A value no rule names keeps the previous state (counted).
  For a stop / fault the newest value of `reason_node_id` is its reason code, and `reasons` maps that
  code to text. Reason nodes are read (and subscribed) before state nodes, so a fault code written
  together with the state arrives first.

Before anything is read, `start` checks that the session's user cannot write any mapped node and refuses
to run otherwise (unless `allow_writable = true`, which is logged on every start).
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from datetime import datetime
from typing import Any, Optional

from collector.errors import CollectorConfigError
from collector.opcua.config import OpcuaConfig, StateMap, TagMap
from collector.opcua.readonly import ReadOnlySession, Reading
from collector.upload import LiveBuffer

log = logging.getLogger("collector.opcua")

STOP_STATES = frozenset({"stopped", "faulted"})


def _number(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    return None


class OpcuaCollector:
    def __init__(self, cfg: OpcuaConfig, buffer: LiveBuffer, *, source: str = "opcua") -> None:
        self.cfg = cfg
        self.buffer = buffer
        self.source = source
        self._tags: dict[str, list[TagMap]] = defaultdict(list)
        self._states: dict[str, list[StateMap]] = defaultdict(list)
        self._reason_nodes: set[str] = set()
        for t in cfg.tags:
            self._tags[t.node_id].append(t)
        for s in cfg.states:
            self._states[s.node_id].append(s)
            if s.reason_node_id:
                self._reason_nodes.add(s.reason_node_id)
        self._last: dict[str, tuple[datetime, Any]] = {}
        self._state: dict[tuple[str, str], str] = {}          # (node_id, machine_id) -> state
        self._reason: dict[str, Optional[str]] = {}
        self.stats: dict[str, int] = defaultdict(int)

    @property
    def read_order(self) -> list[str]:
        """Reason nodes first, then tags, then state nodes (each once)."""
        out: dict[str, None] = {n: None for n in sorted(self._reason_nodes)}
        for n in list(self._tags) + list(self._states):
            out.setdefault(n, None)
        return list(out)

    # ---- mapping (sync: called from the subscription handler and from polling) ------------------

    def handle(self, node_id: str, r: Reading) -> None:
        if node_id in self._reason_nodes and r.good:
            v = None if r.value is None else str(r.value).strip()
            self._reason[node_id] = v or None
        if node_id not in self._tags and node_id not in self._states:
            return
        if not r.good:
            self.stats["bad_status"] += 1
            return
        if self._last.get(node_id) == (r.ts, r.value):
            return                                             # same reading again (poll)
        self._last[node_id] = (r.ts, r.value)
        for t in self._tags.get(node_id, ()):
            v = _number(r.value)
            if v is None:
                self.stats["not_numeric"] += 1
                continue
            self.buffer.add_sample(self.source, t.machine_id, t.tag, r.ts, v, t.unit)
            self.stats["samples"] += 1
        for s in self._states.get(node_id, ()):
            self._state_change(s, r)

    def _state_change(self, s: StateMap, r: Reading) -> None:
        state = s.rule.classify(r.value)
        if state is None:
            self.stats["unknown_state"] += 1
            log.warning("opcua state value not in the rule table", extra={"node_id": s.node_id})
            return
        key = (s.node_id, str(s.machine_id))
        if self._state.get(key) == state:
            return
        self._state[key] = state
        code = text = None
        if state in STOP_STATES and s.reason_node_id:
            code = self._reason.get(s.reason_node_id)
            text = s.reasons.get(code) if code else None
        self.buffer.add_event(self.source, s.machine_id, state, r.ts, code, text)
        self.stats["events"] += 1

    # ---- session ---------------------------------------------------------------------------------

    async def start(self, session: ReadOnlySession) -> None:
        """Check the session is read-only, then subscribe (subscribe mode). Poll mode reads in poll_once."""
        writable = await session.check_read_only(self.read_order)
        self.stats["writable_nodes"] = len(writable)
        if writable and not self.cfg.allow_writable:
            raise CollectorConfigError(
                f"the OPC UA user {session.user!r} can write {len(writable)} mapped node(s) "
                f"(first: {writable[0]}); connect as a read-only user (docs/integrations/opcua.md)",
                details={"writable": writable[:20], "user": session.user})
        if writable:
            log.warning("opcua session can write mapped nodes; allow_writable is set",
                        extra={"count": len(writable), "user": session.user})
        if self.cfg.mode == "subscribe":
            await session.subscribe(self.read_order, self.cfg.interval_ms, self.handle)

    async def poll_once(self, session: ReadOnlySession) -> None:
        order = self.read_order
        for nid, r in zip(order, await session.read(order)):
            self.handle(nid, r)

    def forget_states(self) -> None:
        """After a reconnect the first reading of each state node is sent again (the API ignores repeats)."""
        self._state.clear()
        self._last.clear()


__all__ = ["OpcuaCollector"]
