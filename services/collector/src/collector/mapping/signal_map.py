"""The signal map as a local file on the collector host (brief 281): "save straight to the collector config".

    [[signal]]
    address = "Program:Filler.Good_Count"
    machine_id = "0193..."          # installed-base id, optional
    machine_name = "Filler"
    role = "good_count"             # run_state | good_count | fault_code | cycle_complete | e_stop | ...
    polarity = "true_means_ok"      # e_stop only, optional

Set `signal_map_file` in the connection config and the runner subscribes these addresses instead of asking the
API. The file only names addresses to READ. There is no key for a value, a write or a setpoint, and unknown keys
are refused. Saved atomically, so a crash never leaves half a map.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any, Iterable, Mapping

from collector.errors import CollectorConfigError
from collector.mapping.uplink import SignalMap

ROLES = frozenset({"run_state", "good_count", "reject_count", "fault_code", "speed", "cycle_complete", "e_stop"})
FIELDS = ("address", "machine_id", "machine_name", "role", "polarity", "ideal_cycle_seconds")
MAX_SIGNALS = 5_000


def _item(raw: Mapping[str, Any], n: int) -> dict[str, Any]:
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise CollectorConfigError(f"signal {n}: unknown keys {', '.join(unknown)} (a map only names what to read)")
    address, role = str(raw.get("address") or "").strip(), str(raw.get("role") or "")
    if not address or any(c in address for c in "\r\n\x00"):
        raise CollectorConfigError(f"signal {n}: address is missing or has control characters")
    if role not in ROLES:
        raise CollectorConfigError(f"signal {n}: role must be one of {', '.join(sorted(ROLES))}")
    out: dict[str, Any] = {"address": address, "role": role, "params": {}}
    for k in ("machine_id", "machine_name"):
        if raw.get(k):
            out[k] = str(raw[k])
    if raw.get("polarity"):
        if raw["polarity"] not in ("true_means_ok", "true_means_stopped"):
            raise CollectorConfigError(f"signal {n}: polarity must be true_means_ok or true_means_stopped")
        out["params"]["polarity"] = raw["polarity"]
    if raw.get("ideal_cycle_seconds") is not None:
        out["params"]["ideal_cycle_seconds"] = float(raw["ideal_cycle_seconds"])
    return out


def load_signal_map(path: str | Path) -> SignalMap:
    p = Path(path)
    if not p.is_file():
        raise CollectorConfigError(f"Signal map file not found: {p}")
    try:
        doc = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise CollectorConfigError(f"Signal map is not valid TOML: {e}") from e
    unknown = sorted(set(doc) - {"signal"})
    if unknown:
        raise CollectorConfigError(f"unknown top-level keys in the signal map: {', '.join(unknown)}")
    rows = list(doc.get("signal") or [])
    if len(rows) > MAX_SIGNALS:
        raise CollectorConfigError(f"a signal map holds at most {MAX_SIGNALS} signals")
    return SignalMap(status="mapped", items=[_item(r, i + 1) for i, r in enumerate(rows)])


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_signal_map(path: str | Path, items: Iterable[Mapping[str, Any]]) -> int:
    """Validate and save; returns how many signals were written. The same address twice is refused."""
    rows = []
    for n, raw in enumerate(items, 1):
        extra = sorted(set(raw) - set(FIELDS) - {"params"})
        if extra:
            raise CollectorConfigError(f"signal {n}: unknown keys {', '.join(extra)} (a map only names what to read)")
        flat = {k: raw.get(k) for k in FIELDS if raw.get(k) is not None}
        params = raw.get("params") or {}
        for k in ("polarity", "ideal_cycle_seconds"):
            if k in params and k not in flat:
                flat[k] = params[k]
        rows.append(_item(flat, n))
    seen: set[str] = set()
    for r in rows:
        if r["address"] in seen:
            raise CollectorConfigError(f"address {r['address']} is mapped twice")
        seen.add(r["address"])
    if len(rows) > MAX_SIGNALS:
        raise CollectorConfigError(f"a signal map holds at most {MAX_SIGNALS} signals")
    lines = ["# Signal map saved from the mapping review. Addresses to READ; nothing here writes to a controller.\n"]
    for r in rows:
        lines.append("\n[[signal]]\n")
        lines.append(f"address = {_q(r['address'])}\n")
        for k in ("machine_id", "machine_name"):
            if k in r:
                lines.append(f"{k} = {_q(r[k])}\n")
        lines.append(f"role = {_q(r['role'])}\n")
        if "polarity" in r["params"]:
            lines.append(f"polarity = {_q(r['params']['polarity'])}\n")
        if "ideal_cycle_seconds" in r["params"]:
            lines.append(f"ideal_cycle_seconds = {r['params']['ideal_cycle_seconds']!r}\n")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text("".join(lines), encoding="utf-8")
    os.replace(tmp, p)
    load_signal_map(p)                                         # what we wrote must read back
    return len(rows)
