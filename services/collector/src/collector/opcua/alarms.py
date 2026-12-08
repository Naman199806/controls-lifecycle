"""HMI / PLC alarms over OPC UA (brief 91): alarm words or A&C events -> `faulted` state events. Read-only.

Two sources, chosen per server:
  * OPC UA Alarms & Conditions events, where the server offers them and the session has
    `subscribe_events` (see Integration notes): each event's ConditionName (or Message text) is looked up in
    the confirmed alarm map; an alarm that turns active becomes a `faulted` event.
  * Otherwise mapped alarm tags are read (subscribed or polled): `parser.hmi.AlarmWordDecoder` turns a bit
    change on a configured alarm word / DINT into raised and cleared alarms.
A newly raised alarm is buffered as a `faulted` state event with `reason_code` = its fault code and
`reason_text` = its alarm text: the existing upload shape (POST /collector/events), so KPIs, live status and
incidents all see it. With `clear_state = "running"` the machine goes back to running once its last active
alarm clears (off by default: a separate state tag usually says that).

The alarm map comes from the API (`GET /collector/alarm-map?machine_id=`, confirmed rows only). Before
anything is read, `start` checks that the session cannot write any alarm node and refuses otherwise. This
module has no write, call or set method and never calls one (tests/opcua/test_opcua_alarms.py).
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional, Sequence
from uuid import UUID

from parser.hmi import AlarmDef, AlarmWordDecoder

from collector.errors import CollectorConfigError
from collector.opcua.readonly import Reading

log = logging.getLogger("collector.opcua.alarms")

CLEAR_STATES = ("running", "idle")
MAX_ALARM_NODES = 500
_NODE_KEYS = {"node_id", "machine_id", "tag"}


@dataclass(frozen=True)
class AlarmNode:
    """One OPC UA node that carries a mapped alarm tag (an alarm word, DINT, boolean or fault-code value)."""
    node_id: str
    machine_id: UUID
    tag: str                          # the tag name as the alarm map writes it ("DB_Alarms.AlarmWord1")


def node_for_tag(template: str, tag: str) -> str:
    """Node id for a tag name from a template such as "ns=2;s={tag}" (Kepware, Logix, TIA OPC UA servers)."""
    if "{tag}" not in template:
        raise CollectorConfigError("an alarm node template needs {tag}", details={"template": template})
    return template.replace("{tag}", tag)


def parse_alarm_nodes(raw: Sequence[Mapping[str, Any]]) -> list[AlarmNode]:
    """[[opcua.alarms]] entries: node_id, machine_id, tag."""
    out: list[AlarmNode] = []
    for i, r in enumerate(raw):
        extra = set(r) - _NODE_KEYS
        if extra:
            raise CollectorConfigError(f"opcua.alarms[{i}] has unknown keys {sorted(extra)}")
        try:
            out.append(AlarmNode(node_id=str(r["node_id"]).strip(), machine_id=UUID(str(r["machine_id"])),
                                 tag=str(r["tag"]).strip()))
        except (KeyError, ValueError) as exc:
            raise CollectorConfigError(f"opcua.alarms[{i}] needs node_id, machine_id (a UUID) and tag") from exc
    if len(out) > MAX_ALARM_NODES:
        raise CollectorConfigError(f"at most {MAX_ALARM_NODES} alarm nodes")
    return out


def nodes_from_map(machine_id: UUID, alarms: Iterable[AlarmDef], template: str) -> list[AlarmNode]:
    """One node per distinct tag of a machine's alarm map, with node ids from `template`."""
    tags = sorted({a.tag for a in alarms if a.tag and a.trigger in ("bit", "value", "digital")})
    return [AlarmNode(node_for_tag(template, t), machine_id, t) for t in tags[:MAX_ALARM_NODES]]


def fetch_alarm_map(http: Any, machine_id: UUID) -> list[AlarmDef]:
    """Confirmed alarm map rows for a machine from the API (API key with ingest:write). Read only."""
    r = http.get("/collector/alarm-map", params={"machine_id": str(machine_id)})
    if r.status_code != 200:
        raise CollectorConfigError(f"alarm map fetch failed with HTTP {r.status_code}",
                                   details={"status": r.status_code, "machine_id": str(machine_id)})
    out = []
    for a in r.json().get("items", []):
        out.append(AlarmDef(number=a["alarm_number"], text=a.get("alarm_text") or "", tag=a.get("tag"),
                            bit=a.get("bit"), trigger=a.get("trigger") or "bit", trigger_value=a.get("trigger_value"),
                            severity=a.get("severity"), fault_code=a.get("fault_code") or a["alarm_number"]))
    return out


def _active_flag(v: Any) -> Optional[bool]:
    """A&C ActiveState: a bool (ActiveState/Id), or LocalizedText "Active" / "Inactive"."""
    if isinstance(v, bool):
        return v
    text = getattr(v, "Text", v)
    if isinstance(text, str):
        t = text.strip().lower()
        if t in ("active", "true", "1", "in alarm"):
            return True
        if t in ("inactive", "false", "0", "normal"):
            return False
    return None


def _text(v: Any) -> str:
    return str(getattr(v, "Text", v) or "").strip()


class AlarmWatcher:
    """Alarm nodes / A&C events for one or more machines -> faulted state events in the disk buffer."""

    def __init__(self, buffer: Any, nodes: Sequence[AlarmNode], alarms: Mapping[UUID, Sequence[AlarmDef]], *,
                 source: str = "opcua", clear_state: Optional[str] = None) -> None:
        if clear_state is not None and clear_state not in CLEAR_STATES:
            raise CollectorConfigError(f"clear_state must be one of {list(CLEAR_STATES)} or unset")
        self.buffer = buffer
        self.source = source
        self.clear_state = clear_state
        self._nodes: dict[str, list[AlarmNode]] = defaultdict(list)
        for n in nodes:
            self._nodes[n.node_id].append(n)
        self._defs = {UUID(str(m)): list(d) for m, d in alarms.items()}
        self._decoders = {m: AlarmWordDecoder(d) for m, d in self._defs.items()}
        self._by_name: dict[UUID, dict[str, AlarmDef]] = {}
        for m, defs in self._defs.items():
            idx: dict[str, AlarmDef] = {}
            for a in defs:
                idx.setdefault(a.number.casefold(), a)
                if a.text:
                    idx.setdefault(a.text.casefold(), a)
            self._by_name[m] = idx
        self._event_active: dict[UUID, set[str]] = defaultdict(set)
        self.stats: dict[str, int] = defaultdict(int)
        unmapped = [n.tag for ns in self._nodes.values() for n in ns
                    if n.machine_id not in self._decoders or n.tag not in self._decoders[n.machine_id].tags]
        if unmapped:
            log.warning("alarm nodes with no confirmed alarm map rows", extra={"tags": unmapped[:20]})

    @property
    def read_order(self) -> list[str]:
        return list(self._nodes)

    def active(self, machine_id: UUID) -> set[str]:
        d = self._decoders.get(machine_id)
        return (d.active() if d else set()) | self._event_active.get(machine_id, set())

    # ---- mapping (sync: called from the subscription handler and from polling) -------------------

    def _fault(self, machine_id: UUID, a: AlarmDef, ts: datetime) -> None:
        self.buffer.add_event(self.source, machine_id, "faulted", ts, a.fault_code[:100], (a.text or None) and a.text[:500])
        self.stats["alarms_raised"] += 1

    def _maybe_clear(self, machine_id: UUID, ts: datetime) -> None:
        if self.clear_state and not self.active(machine_id):
            self.buffer.add_event(self.source, machine_id, self.clear_state, ts, None, None)
            self.stats["alarms_cleared_all"] += 1

    def handle(self, node_id: str, r: Reading) -> None:
        """A new reading of an alarm node: raised alarms become faulted events, in alarm-map order."""
        if node_id not in self._nodes:
            return
        if not r.good:
            self.stats["bad_status"] += 1
            return
        for n in self._nodes[node_id]:
            dec = self._decoders.get(n.machine_id)
            if dec is None:
                continue
            raised, cleared = dec.update(n.tag, r.value)
            for a in raised:
                self._fault(n.machine_id, a, r.ts)
            if cleared:
                self.stats["alarms_cleared"] += len(cleared)
                self._maybe_clear(n.machine_id, r.ts)

    def handle_condition(self, machine_id: UUID, fields: Mapping[str, Any]) -> None:
        """One OPC UA A&C event (fields by browse name: ConditionName, SourceName, Message, ActiveState, Time).
        The condition is matched to the alarm map by name / number, else by message text; unknown conditions
        still raise a fault with the condition name as reason code (so nothing is silently dropped)."""
        machine_id = UUID(str(machine_id))
        name = _text(fields.get("ConditionName")) or _text(fields.get("SourceName"))
        message = _text(fields.get("Message"))
        active = _active_flag(fields.get("ActiveState"))
        if (not name and not message) or active is None:
            self.stats["events_ignored"] += 1
            return
        ts = fields.get("Time")
        ts = ts.astimezone(timezone.utc) if isinstance(ts, datetime) and ts.tzinfo else (
            ts.replace(tzinfo=timezone.utc) if isinstance(ts, datetime) else datetime.now(timezone.utc))
        idx = self._by_name.get(machine_id, {})
        a = idx.get(name.casefold()) or idx.get(message.casefold())
        if a is None:
            self.stats["events_unmapped"] += 1
            a = AlarmDef(number=name or message[:100], text=message or name, tag=None, bit=None)
        key = a.number
        current = self._event_active[machine_id]
        if active and key not in current:
            current.add(key)
            self._fault(machine_id, a, ts)
        elif not active and key in current:
            current.discard(key)
            self.stats["alarms_cleared"] += 1
            self._maybe_clear(machine_id, ts)

    # ---- session ---------------------------------------------------------------------------------

    async def start(self, session: Any, interval_ms: int, *, allow_writable: bool = False,
                    event_machine: Optional[UUID] = None) -> str:
        """Check read-only, then subscribe A&C events (when the session supports them and `event_machine` is
        given) or the alarm nodes. Returns "events", "subscribe" or "none"."""
        writable = await session.check_read_only(self.read_order) if self.read_order else []
        self.stats["writable_nodes"] = len(writable)
        if writable and not allow_writable:
            raise CollectorConfigError(
                f"the OPC UA user can write {len(writable)} alarm node(s) (first: {writable[0]}); "
                "connect as a read-only user (docs/integrations/hmi.md)", details={"writable": writable[:20]})
        if event_machine is not None and hasattr(session, "subscribe_events"):
            await session.subscribe_events(interval_ms, lambda fields: self.handle_condition(event_machine, fields))
            return "events"
        if self.read_order:
            await session.subscribe(self.read_order, interval_ms, self.handle)
            return "subscribe"
        return "none"

    async def poll_once(self, session: Any) -> None:
        order = self.read_order
        if order:
            for nid, r in zip(order, await session.read(order)):
                self.handle(nid, r)

    def forget(self) -> None:
        """After a reconnect, alarms still active are raised again (the API ignores a repeated state)."""
        for d in self._decoders.values():
            d.reset()
        self._event_active.clear()


__all__ = ["AlarmNode", "AlarmWatcher", "CLEAR_STATES", "fetch_alarm_map", "node_for_tag", "nodes_from_map",
           "parse_alarm_nodes"]
