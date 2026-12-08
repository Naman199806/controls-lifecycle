"""The OPC UA collector loop: connect (read-only), subscribe or poll, buffer to disk, upload in batches.

Three tasks share one stop event:
  reader    connect -> read-only check -> subscribe / poll (tags, states, HMI alarms); a lost server is retried
            with backoff (1 s, 2 s, 4 s ... 60 s) while buffered data keeps uploading.
  uploader  every flush_interval_s, `LiveUploader.flush` in a worker thread (HTTP is blocking).
  sync      every alarm_options.refresh_s: fetch the confirmed HMI alarm map (until it loads) and the live watch
            list (brief 91); when either changes, the reader resubscribes on the same session.
A config problem (for example a session that can write) stops all of them and is raised to the caller.

HMI alarms and the watch list (brief 91, wired in brief 97) come from two optional config sections, read here
because `config.parse_opcua_config` refuses keys it does not know:

    [[opcua.alarms]]                            # an alarm word / DINT / bit node of the PLC or HMI
    node_id = "ns=2;s=Filler3.Alarms"
    machine_id = "<machine uuid>"
    tag = "Filler3.Alarms"                     # the tag name as the confirmed alarm map writes it

    [opcua.alarm_options]
    node_template = "ns=2;s={tag}"             # node ids for alarm-map and watch-list tags not listed above
    machines = ["<machine uuid>"]              # fetch these machines' alarm maps (default: machines above)
    events_machine = "<machine uuid>"          # use OPC UA Alarms & Conditions events for this machine
    clear_state = "running"                    # optional: state sent when the last active alarm clears
    watchlist = true                           # subscribe the platform's watch list (needs node_template)
    refresh_s = 60

Read-only always: alarms and watch-list tags are read like any other node (the session's write access is
checked first and refused); nothing here writes to an OPC UA server, PLC or HMI.
"""
from __future__ import annotations

import asyncio
import logging
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from uuid import UUID

import httpx

from collector.errors import CollectorConfigError
from collector.opcua.alarms import (
    CLEAR_STATES, AlarmNode, AlarmWatcher, fetch_alarm_map, node_for_tag, nodes_from_map, parse_alarm_nodes,
)
from collector.opcua.collector import OpcuaCollector
from collector.opcua.config import LiveConfig, parse_opcua_config
from collector.opcua.readonly import OpcuaUnavailable, ReadOnlySession
from collector.outbox import backoff_seconds
from collector.upload import LiveBuffer, LiveUploader
from collector.watchlist import WatchlistSync, with_watchlist

log = logging.getLogger("collector.opcua")

SERVER_STATE_NODE = "i=2259"            # Server.ServerStatus.State: read as a cheap liveness check
MAX_RECONNECT_S = 60.0
_OPTION_KEYS = {"node_template", "machines", "events_machine", "clear_state", "watchlist", "refresh_s"}


# ---- [[opcua.alarms]] / [opcua.alarm_options] ------------------------------------------------------

@dataclass(frozen=True)
class AlarmSettings:
    nodes: tuple[AlarmNode, ...] = ()
    machines: tuple[UUID, ...] = ()
    node_template: Optional[str] = None
    events_machine: Optional[UUID] = None
    clear_state: Optional[str] = None
    watchlist: bool = False
    refresh_s: float = 60.0

    @property
    def alarm_machines(self) -> list[UUID]:
        out = dict.fromkeys([*self.machines, *(n.machine_id for n in self.nodes)])
        if self.events_machine is not None:
            out[self.events_machine] = None
        return list(out)

    @property
    def alarms_enabled(self) -> bool:
        return bool(self.alarm_machines)


def _uuid(v: Any, where: str) -> UUID:
    try:
        return UUID(str(v))
    except ValueError as exc:
        raise CollectorConfigError(f"{where} must be a machine UUID") from exc


def parse_alarm_settings(alarms: Any, options: Any) -> AlarmSettings:
    """The two optional sections, validated (unknown keys refused: there is no write option)."""
    nodes = parse_alarm_nodes(list(alarms or []))
    o = dict(options or {})
    extra = sorted(set(o) - _OPTION_KEYS)
    if extra:
        raise CollectorConfigError(f"unknown keys in [opcua.alarm_options]: {', '.join(extra)} "
                                   "(the collector only reads; there is no write option)")
    template = o.get("node_template")
    if template is not None:
        node_for_tag(str(template), "x")                       # needs {tag}
    clear = o.get("clear_state")
    if clear is not None and clear not in CLEAR_STATES:
        raise CollectorConfigError(f"clear_state must be one of {list(CLEAR_STATES)} or unset")
    machines = tuple(_uuid(m, "opcua.alarm_options.machines[]") for m in (o.get("machines") or []))
    events = _uuid(o["events_machine"], "opcua.alarm_options.events_machine") if o.get("events_machine") else None
    watch = bool(o.get("watchlist", False))
    if watch and not template:
        raise CollectorConfigError("opcua.alarm_options.watchlist needs node_template (tag names -> node ids)")
    if machines and not template and not nodes:
        raise CollectorConfigError("opcua.alarm_options.machines needs node_template or [[opcua.alarms]] nodes")
    try:
        refresh = float(o.get("refresh_s", 60.0))
    except (TypeError, ValueError) as exc:
        raise CollectorConfigError("opcua.alarm_options.refresh_s must be a number of seconds") from exc
    if not 1.0 <= refresh <= 3600:
        raise CollectorConfigError("opcua.alarm_options.refresh_s must be between 1 and 3600 seconds")
    return AlarmSettings(nodes=tuple(nodes), machines=machines, node_template=str(template) if template else None,
                         events_machine=events, clear_state=clear, watchlist=watch, refresh_s=refresh)


def split_alarm_config(raw: Mapping) -> tuple[dict, AlarmSettings]:
    """Take `opcua.alarms` and `opcua.alarm_options` out of a raw config dict: (the rest, AlarmSettings)."""
    rest = dict(raw)
    o = rest.get("opcua")
    if not isinstance(o, Mapping):
        return rest, AlarmSettings()
    o = dict(o)
    alarms, options = o.pop("alarms", None), o.pop("alarm_options", None)
    rest["opcua"] = o
    return rest, parse_alarm_settings(alarms, options)


def parse_live_config(raw: Mapping, *, base_dir: Path = Path("."),
                      check_files: bool = True) -> tuple[LiveConfig, AlarmSettings]:
    rest, alarms = split_alarm_config(raw)
    return parse_opcua_config(rest, base_dir=base_dir, check_files=check_files), alarms


def load_live_config(path: str | Path, *, check_files: bool = True) -> tuple[LiveConfig, AlarmSettings]:
    """Like `config.load_opcua_config`, plus the alarm / watch-list sections."""
    p = Path(path)
    if not p.is_file():
        raise CollectorConfigError(f"Config file not found: {p}", details={"path": str(p)})
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise CollectorConfigError(f"Config file is not valid TOML: {e}", details={"path": str(p)}) from e
    return parse_live_config(raw, base_dir=p.parent, check_files=check_files)


# ---- alarm map + watch list state ------------------------------------------------------------------

class _Extras:
    """The alarm watcher and the watch list, refreshed from the API. `changed` asks the reader to resubscribe."""

    def __init__(self, cfg: LiveConfig, alarms: AlarmSettings, http: Any, buffer: LiveBuffer):
        self.cfg, self.alarms, self.http, self.buffer = cfg, alarms, http, buffer
        self.watcher: Optional[AlarmWatcher] = None
        machines = dict.fromkeys([*cfg.opcua.machine_ids, *alarms.alarm_machines])
        self.sync = WatchlistSync(http, sorted(machines, key=str)) if alarms.watchlist else None
        self.changed = asyncio.Event()
        self.stats: dict[str, Any] = {}

    def opcua_cfg(self):
        if self.sync is None or not self.sync.current:
            return self.cfg.opcua
        return with_watchlist(self.cfg.opcua, self.sync.current, self.alarms.node_template or "")

    def _build_watcher(self) -> bool:
        """Fetch every alarm machine's confirmed map; build the watcher once all loaded. True when built now."""
        if self.watcher is not None or not self.alarms.alarms_enabled:
            return False
        defs: dict[UUID, list] = {}
        for m in self.alarms.alarm_machines:
            try:
                defs[m] = fetch_alarm_map(self.http, m)
            except Exception as exc:  # noqa: BLE001 - API down or no scope: tags keep flowing, retried later
                self.stats["alarm_map_error"] = type(exc).__name__
                log.warning("alarm map fetch failed", extra={"machine_id": str(m), "error": type(exc).__name__})
                return False
        nodes: dict[tuple[str, UUID], AlarmNode] = {(n.node_id, n.machine_id): n for n in self.alarms.nodes}
        if self.alarms.node_template:
            for m, d in defs.items():
                for n in nodes_from_map(m, d, self.alarms.node_template):
                    nodes.setdefault((n.node_id, n.machine_id), n)
        self.watcher = AlarmWatcher(self.buffer, list(nodes.values()), defs, clear_state=self.alarms.clear_state)
        self.stats.update(alarm_map_error=None, alarm_nodes=len(nodes),
                          alarm_rows=sum(len(d) for d in defs.values()))
        return True

    def refresh(self) -> bool:
        """Blocking (HTTP): run in a worker thread. True when the reader should resubscribe."""
        changed = self._build_watcher()
        if self.sync is not None and self.sync.refresh():
            changed = True
            self.stats["watch_tags"] = len(self.sync.current)
        return changed


async def _start_alarms(watcher: AlarmWatcher, session: Any, cfg: LiveConfig, alarms: AlarmSettings) -> str:
    if cfg.opcua.mode == "subscribe" or alarms.events_machine is not None:
        return await watcher.start(session, cfg.opcua.interval_ms, allow_writable=cfg.opcua.allow_writable,
                                   event_machine=alarms.events_machine)
    # poll mode: the same read-only check, then `poll_once` on every loop
    writable = await session.check_read_only(watcher.read_order) if watcher.read_order else []
    watcher.stats["writable_nodes"] = len(writable)
    if writable and not cfg.opcua.allow_writable:
        raise CollectorConfigError(
            f"the OPC UA user can write {len(writable)} alarm node(s) (first: {writable[0]}); "
            "connect as a read-only user (docs/integrations/hmi.md)", details={"writable": writable[:20]})
    return "poll"


# ---- the loop ---------------------------------------------------------------------------------------

def _session_factory(cfg: LiveConfig, password: Optional[str]) -> Callable[[], ReadOnlySession]:
    o = cfg.opcua
    return lambda: ReadOnlySession(o.endpoint, username=o.username, password=password, security=o.security,
                                   certificate=str(o.certificate) if o.certificate else None,
                                   private_key=str(o.private_key) if o.private_key else None,
                                   timeout=o.timeout_s)


async def _wait(stop: asyncio.Event, seconds: float, *also: asyncio.Event) -> None:
    waits = [asyncio.ensure_future(e.wait()) for e in (stop, *also)]
    try:
        await asyncio.wait(waits, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for w in waits:
            w.cancel()


async def run_collector(cfg: LiveConfig, *, http: httpx.Client, stop: asyncio.Event,
                        session_factory: Optional[Callable[[], ReadOnlySession]] = None,
                        password: Optional[str] = None, reconnect_base_s: float = 1.0,
                        backoff: Callable[[int], float] = backoff_seconds,
                        stats_out: Optional[dict[str, Any]] = None,
                        alarms: Optional[AlarmSettings] = None) -> dict[str, Any]:
    """Run until `stop` is set. Returns (and keeps updating `stats_out` with) counters for the doctor."""
    stats: dict[str, Any] = stats_out if stats_out is not None else {}
    stats.update(connected=False, reconnects=0, last_error=None)
    alarms = alarms or AlarmSettings()
    factory = session_factory or _session_factory(cfg, password)
    buffer = LiveBuffer(cfg.buffer_path, max_rows=cfg.max_buffer_rows)
    uploader = LiveUploader(http, buffer, backoff=backoff)
    extras = _Extras(cfg, alarms, http, buffer)
    if alarms.alarms_enabled or alarms.watchlist:
        await asyncio.to_thread(extras.refresh)                 # first alarm map + watch list before connecting
        extras.changed.clear()
    holder = {"collector": OpcuaCollector(extras.opcua_cfg(), buffer)}
    fatal: list[BaseException] = []

    async def subscribe_all(session: Any) -> None:
        await holder["collector"].start(session)
        if extras.watcher is not None:
            stats["alarm_mode"] = await _start_alarms(extras.watcher, session, cfg, alarms)

    async def reader() -> None:
        attempts = 0
        interval = cfg.opcua.interval_ms / 1000
        while not stop.is_set():
            session = factory()
            try:
                await session.connect()
                holder["collector"].forget_states()
                if extras.watcher is not None:
                    extras.watcher.forget()
                await subscribe_all(session)
                stats.update(connected=True, last_error=None)
                attempts = 0
                while not stop.is_set():
                    if extras.changed.is_set():                  # new alarm map or watch list: same session
                        extras.changed.clear()
                        await session.unsubscribe_all()
                        holder["collector"] = OpcuaCollector(extras.opcua_cfg(), buffer)
                        await subscribe_all(session)
                        stats["resubscribes"] = stats.get("resubscribes", 0) + 1
                    if cfg.opcua.mode == "poll":
                        await holder["collector"].poll_once(session)
                        if extras.watcher is not None and stats.get("alarm_mode") == "poll":
                            await extras.watcher.poll_once(session)
                    else:
                        alive = (await session.read([SERVER_STATE_NODE]))[0]
                        if not alive.good:
                            raise OpcuaUnavailable("OPC UA server stopped answering")
                    await _wait(stop, interval if cfg.opcua.mode == "poll" else max(interval, 1.0), extras.changed)
            except CollectorConfigError as e:
                fatal.append(e)
                stop.set()
            except Exception as e:                       # server gone, session closed, timeout ...
                attempts += 1
                stats.update(connected=False, reconnects=stats["reconnects"] + 1, last_error=type(e).__name__)
                log.warning("opcua connection lost", extra={"error": type(e).__name__, "attempts": attempts})
                await _wait(stop, min(MAX_RECONNECT_S, reconnect_base_s * 2 ** (attempts - 1)))
            finally:
                await session.unsubscribe_all()
                await session.disconnect()
                stats["connected"] = False

    async def flusher() -> None:
        while not stop.is_set():
            res = await asyncio.to_thread(uploader.flush)
            stats.update(sent_samples=stats.get("sent_samples", 0) + res.sent_samples,
                         sent_events=stats.get("sent_events", 0) + res.sent_events,
                         upload_error=res.error, pending=buffer.pending())
            await _wait(stop, cfg.flush_interval_s)

    async def syncer() -> None:
        if not (alarms.alarms_enabled or alarms.watchlist):
            return
        while not stop.is_set():
            await _wait(stop, alarms.refresh_s)
            if stop.is_set():
                break
            if await asyncio.to_thread(extras.refresh):
                extras.changed.set()

    try:
        await asyncio.gather(reader(), flusher(), syncer())
    finally:
        if not fatal and uploader.next_attempt_at == 0:
            await asyncio.to_thread(uploader.flush)          # last send on a clean stop; the rest stays buffered
        stats.update(holder["collector"].stats, pending=buffer.pending(),
                     **{f"buffer_{k}": v for k, v in buffer.stats().items()})
        stats.update(extras.stats)
        if extras.watcher is not None:
            stats.update({f"alarm_{k}": v for k, v in extras.watcher.stats.items()})
        buffer.close()
    if fatal:
        raise fatal[0]
    return stats


__all__ = ["AlarmSettings", "load_live_config", "parse_alarm_settings", "parse_live_config", "run_collector",
           "split_alarm_config"]
