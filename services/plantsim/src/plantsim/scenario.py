"""Bad-day scenarios: small YAML files, each runnable alone (`python -m plantsim run --scenario network_drop`).

    name: network_drop
    title: Network drop for 5 minutes
    description: ...
    seed: 11
    hours: 8
    channels: [opcua, mqtt, sql, csv]      # which protocols serve the line (default: all four)
    faults:
      - {type: link_drop, at_min: 180, minutes: 5}
    expect:
      health: gap                          # the warning the health page must show: none | gap | down | stale | drift
      note: what this scenario proves

Times are minutes from the start of the shift in simulated time. The rig plays the shift compressed: a shift takes a
few seconds of real time, because only the timestamps are simulated.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml

from plantsim.compare import Window
from plantsim.line import LineSpec

CHANNELS = ("opcua", "mqtt", "sql", "csv")
LIVE = ("opcua", "mqtt")
FILES = ("sql", "csv")

# fault type -> the keys it may carry (besides type, at_min, minutes)
FAULT_KEYS: dict[str, set[str]] = {
    "link_drop": {"channels"},                       # the cable to the PLC / broker is pulled
    "flapping_link": {"channels", "flaps"},          # `flaps` short drops spread over `minutes`
    "plc_restart": {"channels"},                     # tags go Bad quality, counters reset to 0
    "tag_rename": {"tag", "to", "remove"},           # a tag is renamed or removed mid-shift
    "rebirth": {"channels"},                         # Sparkplug rebirth with new aliases
    "alarm_flood": {"count"},                        # `count` alarms inside `minutes`
    "stuck_alarm": {"code"},                         # an alarm that never clears
    "out_of_order": {"channels", "every"},           # every Nth message is delivered late, after the next one
    "duplicates": {"channels", "every"},             # every Nth message is delivered twice
    "clock_skew": {"skew_minutes", "who"},           # who: plc | collector
    "dst_change": {"zone"},                          # exports written in plant local time across the DST change
    "bad_values": {"tag", "values"},                 # NaN, negative and huge readings
    "unit_change": {"tag", "factor", "unit"},        # the unit of a tag changes mid-shift
    "sql_locked": set(),                             # the stop table is locked for `minutes`
    "csv_half_written": set(),                       # an export is picked up while it is still being written
    "csv_twice": set(),                              # the same export is dropped twice
    "api_down": set(),                               # Racklore API unreachable for `minutes`
    "collector_restart": {"edge_rebirth_min"},       # the collector process stops for `minutes`, then starts again
    "buffer_full": {"max_rows"},                     # the outbox disk is nearly full (only the newest rows fit)
}
HEALTH = ("none", "gap", "down", "stale", "drift")


class ScenarioError(ValueError):
    pass


@dataclass(frozen=True)
class Fault:
    type: str
    at_min: float = 0.0
    minutes: float = 0.0
    params: Mapping[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.params.get(key, default)

    def channels(self, default: tuple[str, ...] = LIVE) -> tuple[str, ...]:
        return tuple(self.params.get("channels") or default)


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    description: str
    seed: int = 1
    hours: float = 8.0
    start: Optional[str] = None            # UTC start of the shift, ISO 8601 (default 2026-03-10 06:00:20Z)
    channels: tuple[str, ...] = CHANNELS
    faults: tuple[Fault, ...] = ()
    expect: Mapping[str, Any] = field(default_factory=dict)

    def spec(self) -> LineSpec:
        if self.start:
            return LineSpec(seed=self.seed, hours=self.hours, start=datetime.fromisoformat(self.start.replace("Z", "+00:00")))
        return LineSpec(seed=self.seed, hours=self.hours)

    def of(self, *types: str) -> list[Fault]:
        return [f for f in self.faults if f.type in types]

    def has(self, *types: str) -> bool:
        return bool(self.of(*types))

    @property
    def health(self) -> str:
        return str(self.expect.get("health", "none"))

    def windows(self, start, *types: str, channel: Optional[str] = None) -> list[Window]:
        """The windows (UTC) in which data of `channel` legitimately did not arrive, from fault types `types`."""
        out: list[Window] = []
        for f in self.of(*types):
            if channel is not None and channel not in f.channels():
                continue
            a = start + timedelta(minutes=f.at_min)
            if f.type == "flapping_link":
                n = int(f.get("flaps", 4))
                step = f.minutes / n
                for i in range(n):
                    out.append((a + timedelta(minutes=i * step), a + timedelta(minutes=i * step + step / 2)))
            else:
                out.append((a, a + timedelta(minutes=f.minutes)))
        return out


def parse_scenario(raw: Mapping[str, Any], *, source: str = "scenario") -> Scenario:
    allowed = {"name", "title", "description", "seed", "hours", "start", "channels", "faults", "expect"}
    extra = sorted(set(raw) - allowed)
    if extra:
        raise ScenarioError(f"{source}: unknown keys {extra}")
    for k in ("name", "title"):
        if not raw.get(k):
            raise ScenarioError(f"{source}: {k} is required")
    channels = tuple(raw.get("channels") or CHANNELS)
    bad = [c for c in channels if c not in CHANNELS]
    if bad:
        raise ScenarioError(f"{source}: unknown channels {bad} (use {list(CHANNELS)})")
    faults = []
    for i, f in enumerate(raw.get("faults") or []):
        f = dict(f)
        t = f.pop("type", None)
        if t not in FAULT_KEYS:
            raise ScenarioError(f"{source}: fault {i} has unknown type {t!r} (use one of {sorted(FAULT_KEYS)})")
        at, minutes = float(f.pop("at_min", 0.0)), float(f.pop("minutes", 0.0))
        extra = sorted(set(f) - FAULT_KEYS[t])
        if extra:
            raise ScenarioError(f"{source}: fault {t} has unknown keys {extra}")
        if at < 0 or minutes < 0 or at + minutes > float(raw.get("hours", 8.0)) * 60:
            raise ScenarioError(f"{source}: fault {t} does not fit inside the shift")
        faults.append(Fault(t, at, minutes, f))
    expect = dict(raw.get("expect") or {})
    if expect.get("health", "none") not in HEALTH:
        raise ScenarioError(f"{source}: expect.health must be one of {list(HEALTH)}")
    return Scenario(name=str(raw["name"]), title=str(raw["title"]), description=str(raw.get("description", "")).strip(),
                    seed=int(raw.get("seed", 1)), hours=float(raw.get("hours", 8.0)), start=raw.get("start"), channels=channels,
                    faults=tuple(faults), expect=expect)


def load_scenario(path: str | Path) -> Scenario:
    p = Path(path)
    return parse_scenario(yaml.safe_load(p.read_text(encoding="utf-8")) or {}, source=p.name)


SCENARIO_DIR = Path(__file__).parent / "scenarios"


def scenario_names() -> list[str]:
    return sorted(p.stem for p in SCENARIO_DIR.glob("*.yaml"))


def get_scenario(name: str) -> Scenario:
    p = SCENARIO_DIR / f"{name}.yaml"
    if not p.is_file():
        raise ScenarioError(f"no scenario named {name!r} (have: {', '.join(scenario_names())})")
    return load_scenario(p)


__all__ = ["CHANNELS", "FILES", "Fault", "LIVE", "SCENARIO_DIR", "Scenario", "ScenarioError", "get_scenario",
           "load_scenario", "parse_scenario", "scenario_names"]
