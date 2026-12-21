"""Config pulled from Racklore: which addresses to read, how often, and when not to update.

    {"signals": {"<connection id>": [{"address": ..., "machine_id": ..., "role": ..., "params": {...}}]},
     "read": {"period_ms": 500, "flush_interval_s": 5, "health_interval_s": 30, "map_refresh_s": 30},
     "blocked_windows": [{"start": "05:45", "end": "06:30"}]}

Strict allow-list: every key not named here is refused, at every level. There is no key for a value, a write, a
setpoint, a command, a source address, a credential or an update key, so no cloud setting can make the collector do
anything but read. The API refuses the same things (store.collector_fleet); this check is the one that counts, because
it runs on the plant's own PC. A refused document changes nothing: the previous config stays.

Files are written atomically under ``<state_dir>/remote-config``. The signal map is the collector's ordinary
``signal_map_file``, which the running connection re-reads and resubscribes; the disk buffer is never touched, so no
value already read is lost.
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

from collector.errors import CollectorConfigError
from collector.mapping.signal_map import FIELDS, save_signal_map
from collector.updates.windows import check_window

#: read setting -> (lowest, highest)
READ_LIMITS: dict[str, tuple[float, float]] = {
    "period_ms": (100, 60_000), "flush_interval_s": (1, 3600), "health_interval_s": (5, 3600),
    "map_refresh_s": (5, 3600),
}
TOP_KEYS = ("signals", "read", "blocked_windows")
SIGNAL_PARAMS = ("polarity", "ideal_cycle_seconds")
MAX_CONNECTIONS, MAX_WINDOWS = 50, 20
_CONNECTION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")          # it becomes a file name


def _refuse(message: str) -> CollectorConfigError:
    return CollectorConfigError(f"cloud config refused: {message}")


def validate_document(doc: Any) -> dict[str, Any]:
    if not isinstance(doc, dict):
        raise _refuse("it is not an object")
    unknown = sorted(set(doc) - set(TOP_KEYS))
    if unknown:
        raise _refuse(f"unknown keys {', '.join(unknown)}")
    signals = doc.get("signals") or {}
    if not isinstance(signals, dict) or len(signals) > MAX_CONNECTIONS:
        raise _refuse("signals must map a connection id to its list")
    for cid, items in signals.items():
        if not _CONNECTION_ID.match(str(cid)) or not isinstance(items, list):
            raise _refuse("signals must map a connection id to its list")
        for it in items:
            if not isinstance(it, dict) or set(it) - set(FIELDS) - {"params"}:
                raise _refuse(f"a signal may only hold {', '.join(FIELDS)}")
            params = it.get("params") or {}
            if not isinstance(params, dict) or set(params) - set(SIGNAL_PARAMS):
                raise _refuse(f"signal params may only hold {', '.join(SIGNAL_PARAMS)}")
    read = doc.get("read") or {}
    if not isinstance(read, dict) or set(read) - set(READ_LIMITS):
        raise _refuse(f"read may only hold {', '.join(READ_LIMITS)}")
    for k, v in read.items():
        lo, hi = READ_LIMITS[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise _refuse(f"read.{k} must be a number from {lo} to {hi}")
    windows = doc.get("blocked_windows") or []
    if not isinstance(windows, list) or len(windows) > MAX_WINDOWS or not all(isinstance(w, dict) for w in windows):
        raise _refuse("blocked_windows must be a list")
    try:
        for w in windows:
            check_window(w)
    except ValueError as e:
        raise _refuse(str(e)) from e
    return {"signals": signals, "read": read, "blocked_windows": windows}


def config_dir(state_dir: Path) -> Path:
    return Path(state_dir) / "remote-config"


def map_path(state_dir: Path, connection_id: str) -> Path:
    return config_dir(state_dir) / f"{connection_id}.signals.toml"


def write_json(path: Path, doc: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def load_settings(state_dir: Path) -> dict[str, Any]:
    """The applied config: {"version", "read", "blocked_windows", "connections"}; {} before the first one."""
    return read_json(config_dir(state_dir) / "settings.json")


def apply_config(state_dir: Path, version: int, document: Any) -> dict[str, Any]:
    """Validate everything, then write. Raises CollectorConfigError and changes nothing on a bad document."""
    doc = validate_document(document)
    folder = config_dir(state_dir)
    staged: list[tuple[Path, Path]] = []
    try:
        for cid, items in doc["signals"].items():
            tmp = folder / f"{cid}.signals.staged"
            save_signal_map(tmp, items)                       # roles, addresses, duplicates: the collector's own checks
            staged.append((tmp, map_path(state_dir, cid)))
    except (CollectorConfigError, ValueError, TypeError) as e:
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        raise _refuse(getattr(e, "message", str(e))) from e
    for tmp, final in staged:
        os.replace(tmp, final)
    for old in list(folder.glob("*.signals.toml")):
        if old.name.removesuffix(".signals.toml") not in doc["signals"]:
            old.unlink(missing_ok=True)                        # back to the map confirmed in the wizard
    settings = {"version": int(version), "read": doc["read"], "blocked_windows": doc["blocked_windows"],
                "connections": sorted(doc["signals"])}
    write_json(folder / "settings.json", settings)             # last: a crash above means "apply again"
    return settings


def apply_settings(cfg: Any, state_dir: Path) -> Any:
    """A ``mapping.ConnectionConfig`` with the cloud's read settings and signal map put over the local file."""
    changes: dict[str, Any] = dict(load_settings(state_dir).get("read") or {})
    if "period_ms" in changes:
        changes["period_ms"] = int(changes["period_ms"])
    path = map_path(state_dir, cfg.connection_id)
    if path.is_file():
        changes["signal_map_file"] = path
    return dataclasses.replace(cfg, **changes)
